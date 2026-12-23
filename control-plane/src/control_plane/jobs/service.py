import uuid
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import UsableAccounts, find_project, require_use, usable_accounts
from control_plane.auth.principal import Principal
from control_plane.errors import InvalidRequestError, NotFoundError
from control_plane.ids import new_id
from control_plane.jobs.models import Job, JobTrigger, TriggerKind
from control_plane.jobs.schemas import JobCreate, JobUpdate, ScheduleTrigger, Trigger
from control_plane.names import Names, commit_named, saving_name
from control_plane.ports import RunOutputStorage
from control_plane.projects.models import Project
from control_plane.runs.models import Run, RunCause, RunStatus
from control_plane.scripts.models import Script
from control_plane.scripts.parameters import ScriptParameter, Value
from control_plane.scripts.service import change_script, new_script, other_values
from control_plane.sealing import SecretBox
from control_plane.targets.execution import check_starts_no_job, enqueue_run, ensure_no_running_run
from control_plane.targets.models import RunParameters, Target
from control_plane.targets.registry import validate_parameters
from control_plane.targets.schemas import TargetRef
from control_plane.versions import service as versions
from control_plane.versions.models import TargetVersion, TargetVersionFile

type _TriggerList = list[JobTrigger]


def _names(project: Project) -> Names:
    return Names("job", Job, (Job.project_id == project.id,))


class JobService:
    """A project's jobs, as the caller (`principal`) may use them.

    Owners define jobs. Every member may see them and run one now: its parameters are the
    owner's, so it needs no use permission. Other values for a script's parameters do, and so
    does publishing its code. The orchestrator fires their triggers and retries their failed
    runs.
    """

    def __init__(
        self,
        session: AsyncSession,
        secret_box: SecretBox,
        run_outputs: RunOutputStorage,
        principal: Principal,
    ) -> None:
        self.session = session
        self.secret_box = secret_box
        self.run_outputs = run_outputs
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[Job]:
        project = await self._project(project_id)
        result = await self.session.scalars(
            select(Job).where(Job.project_id == project.id).order_by(func.lower(Job.display_name))
        )
        return result.unique().all()

    async def get(self, project_id: str, job_id: str, *, owner: bool = False) -> Job:
        project = await self._project(project_id, owner=owner)
        job = await self.session.scalar(
            select(Job).where(Job.project_id == project.id, Job.short_id == job_id)
        )
        if job is None:
            raise NotFoundError(f"Job '{job_id}' not found in project '{project_id}'")
        return job

    async def usable_accounts(self, project_id: str) -> UsableAccounts:
        project = await self._project(project_id)
        return await usable_accounts(self.session, self.principal, project.id)

    async def create(self, project_id: str, data: JobCreate) -> Job:
        """With a script whose code is in a workspace, also publishes that as version 1: all of
        it is saved, or nothing when the code cannot be published."""
        project = await self._project(project_id, owner=True)
        await _names(project).check_free(self.session, data.display_name)
        script = None
        if data.script is not None:
            target = script = await new_script(
                self.session, self.secret_box, project, data.display_name, data.script
            )
        else:
            assert data.target is not None, "JobCreate takes one of them"
            target = await self._find_target(project, data.target)
        job = Job(
            id=script.id if script else await new_id(self.session, Job),
            project_id=project.id,
            display_name=data.display_name,
            target=target,
            parameters=_checked_parameters(target, data.parameters),
            retries=data.retries,
            retry_delay_seconds=data.retry_delay_seconds,
            enabled=data.enabled,
            triggers=[],
        )
        job.triggers = await self._triggers(project, job, target, [], data.triggers)
        if script is None or script.workspace_code() is None:
            self.session.add(job)
            await commit_named(self.session)
        else:
            await self._save_and_publish(job, script)
        return job

    async def _save_and_publish(self, job: Job, script: Script) -> None:
        packages = await versions.resolve_packages(self.session, script)
        async with saving_name(self.session):
            self.session.add(job)
            await self.session.flush()
            await versions.add_version(self.session, script, packages, self.principal.user_id)
            await self.session.commit()

    async def update(self, project_id: str, job_id: str, data: JobUpdate) -> Job:
        job = await self.get(project_id, job_id, owner=True)
        project = await self.session.get_one(Project, job.project_id)
        target = job.target
        if data.display_name is not None:
            await _names(project).check_free(self.session, data.display_name, besides=job.id)
            job.display_name = data.display_name
            if isinstance(target, Script):
                target.display_name = data.display_name
        if data.script is not None:
            await change_script(
                self.session, self.secret_box, project, _script_of(job), data.script
            )
            job.updated_at = func.now()
        if data.parameters is not None:
            if isinstance(target, Script) and isinstance(data.parameters, dict):
                raise InvalidRequestError(
                    f"The parameters of {target.label} are a list of name, type and value"
                )
            job.parameters = _checked_parameters(target, data.parameters)
        if data.retries is not None:
            job.retries = data.retries
        if data.retry_delay_seconds is not None:
            job.retry_delay_seconds = data.retry_delay_seconds
        if data.triggers is not None:
            job.triggers = await self._triggers(project, job, target, job.triggers, data.triggers)
        if data.enabled is not None and data.enabled != job.enabled:
            job.enabled = data.enabled
            if job.enabled:
                # Its schedules start again from now: times passed while it was disabled
                # are skipped.
                for trigger in job.triggers:
                    trigger.next_run_at = None
            else:
                await self._cancel_waiting_runs(job)
        await commit_named(self.session)
        return job

    async def delete(self, project_id: str, job_id: str) -> None:
        """Deletes the job. Its runs stay in its target's history; those that still wait
        are cancelled. A script goes with its job, and all its runs with it."""
        job = await self.get(project_id, job_id, owner=True)
        if isinstance(job.target, Script):
            await self._delete_script(job.target)
        else:
            await self._cancel_waiting_runs(job)
            await self.session.delete(job)
        await self.session.commit()

    async def _delete_script(self, script: Script) -> None:
        """Its job, triggers, runs, logs and versions go with it (CASCADE)."""
        await check_starts_no_job(self.session, script)
        await ensure_no_running_run(self.session, script)
        # Storage first: if it fails, the rows stay and the delete can be repeated.
        await self.run_outputs.delete_target(script.id)
        await self.session.delete(script)

    async def start_run(
        self, project_id: str, job_id: str, values: Mapping[str, Value] | None = None
    ) -> Run:
        """Queues a run of the job's target with the job's parameters, as if a trigger had
        fired; a disabled job too. A failed run is retried as the job says. `values` are other
        ones for parameters of its script, for this run and its retries."""
        job = await self.get(project_id, job_id)
        target = job.target
        parameters = other_values(job, values) if values else job.parameters
        if parameters != job.parameters:
            await require_use(
                self.session, self.principal, target.run_as, f"run {target.label} with other values"
            )
        if target.workspace_code() is not None:
            await versions.check_runnable(self.session, target)
        return await enqueue_run(
            self.session,
            target,
            parameters,
            started_by_id=self.principal.user_id,
            job_id=job.id,
            cause=RunCause.MANUAL,
        )

    async def list_runs(self, project_id: str, job_id: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        job = await self.get(project_id, job_id)
        result = await self.session.scalars(
            select(Run)
            .where(Run.job_id == job.id)
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(limit)
        )
        return result.all()

    async def publish(self, project_id: str, job_id: str) -> TargetVersion:
        """Publishes the folder of the job's script as the next version, which runs run from
        then on."""
        script = _published_script_of(await self.get(project_id, job_id))
        await require_use(self.session, self.principal, script.run_as, f"publish {script.label}")
        return await versions.publish(self.session, script, self.principal.user_id)

    async def changes(self, project_id: str, job_id: str) -> versions.Changes:
        """What publishing now would change."""
        script = _published_script_of(await self.get(project_id, job_id))
        return await versions.changes(self.session, script)

    async def list_versions(self, project_id: str, job_id: str) -> Sequence[TargetVersion]:
        """The latest first."""
        script = _published_script_of(await self.get(project_id, job_id))
        return await versions.list_versions(self.session, script)

    async def get_version(
        self, project_id: str, job_id: str, number: int
    ) -> tuple[TargetVersion, Sequence[TargetVersionFile]]:
        script = _published_script_of(await self.get(project_id, job_id))
        return await versions.get_version(self.session, script, number)

    async def _triggers(
        self,
        project: Project,
        job: Job,
        target: Target,
        current: Sequence[JobTrigger],
        wanted: Sequence[Trigger],
    ) -> _TriggerList:
        """The job's triggers as `wanted` says. A trigger equal to a current one is that
        one, so that a schedule keeps its next time."""
        unused = list(current)
        triggers: list[JobTrigger] = []
        upstreams: list[Target] = []
        for item in wanted:
            if isinstance(item, ScheduleTrigger):
                trigger = JobTrigger(
                    project_id=project.id,
                    kind=TriggerKind.SCHEDULE,
                    cron=item.cron,
                    timezone=item.timezone,
                )
            else:
                upstream = await self._find_target(project, item.target)
                upstreams.append(upstream)
                trigger = JobTrigger(
                    project_id=project.id,
                    kind=TriggerKind.AFTER,
                    after_target=upstream,
                )
            key = _key(trigger)
            if key in {_key(t) for t in triggers}:
                raise InvalidRequestError(f"The job has the same trigger twice: {_explain(key)}")
            same = next((t for t in unused if _key(t) == key), None)
            if same is not None:
                unused.remove(same)
                trigger = same
            triggers.append(trigger)
        await self._check_no_loop(project, job, target, upstreams)
        return triggers

    async def _check_no_loop(
        self, project: Project, job: Job, target: Target, upstreams: Iterable[Target]
    ) -> None:
        """Refuses after triggers that would start one another in a loop: a target that,
        through the jobs of the project, starts the very target it runs after."""
        upstreams = list(upstreams)
        if not upstreams:
            return
        rows = await self.session.execute(
            select(Job.target_id, JobTrigger.after_target_id)
            .join(JobTrigger, JobTrigger.job_id == Job.id)
            .where(
                Job.project_id == project.id,
                Job.id != job.id,
                JobTrigger.kind == TriggerKind.AFTER,
            )
        )
        starts: dict[uuid.UUID, set[uuid.UUID]] = {}
        for target_id, after_target_id in rows:
            assert after_target_id is not None
            starts.setdefault(after_target_id, set()).add(target_id)
        names = {target.id: target.label} | {u.id: u.label for u in upstreams}
        for upstream in upstreams:
            path = _path(starts, target.id, upstream.id)
            if path is None:
                continue
            missing = [node for node in path if node not in names]
            if missing:
                found = await self.session.scalars(select(Target).where(Target.id.in_(missing)))
                for row in found:
                    names[row.id] = row.label
            loop = [upstream.id, *path]
            raise InvalidRequestError(
                "These triggers would start one another in a loop: "
                + " → ".join(names[node] for node in loop)
            )

    async def _cancel_waiting_runs(self, job: Job) -> None:
        await self.session.execute(
            update(Run)
            .where(Run.job_id == job.id, Run.status == RunStatus.QUEUED)
            .values(status=RunStatus.CANCELLED, finished_at=func.now())
            .execution_options(synchronize_session=False)
        )

    async def _find_target(self, project: Project, ref: TargetRef) -> Target:
        target = await self.session.scalar(
            select(Target).where(
                Target.project_id == project.id,
                Target.kind == ref.kind,
                Target.short_id == ref.id,
            )
        )
        if target is None:
            raise InvalidRequestError(
                f"Project '{project.display_name}' has no {ref.kind.value} '{ref.id}'"
            )
        return target

    async def _project(self, project_id: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, project_id, owner=owner)


def _script_of(job: Job) -> Script:
    """The job's script. Another target publishes and changes its code itself, with its own
    rules about who may."""
    if not isinstance(job.target, Script):
        raise InvalidRequestError(
            f"Job '{job.display_name}' runs {job.target.label}: it has no script of its own"
        )
    return job.target


def _published_script_of(job: Job) -> Script:
    """The job's script, for what only published code has."""
    script = _script_of(job)
    if script.workspace_code() is None:
        raise InvalidRequestError(
            f"The code of {script.label} comes from Git: it is not published and has no versions, "
            "as each run takes the latest commit"
        )
    return script


def _checked_parameters(
    target: Target, given: list[ScriptParameter] | dict[str, Any]
) -> RunParameters:
    """A job's parameters for its target, as the job keeps them."""
    if isinstance(given, dict):
        return validate_parameters(target, given)
    if not isinstance(target, Script):
        raise InvalidRequestError(f"{target.label} takes no list of parameters: only a script does")
    return [parameter.model_dump(mode="json") for parameter in given]


def _key(trigger: JobTrigger) -> tuple[Any, ...]:
    """What makes two triggers the same."""
    if trigger.kind == TriggerKind.SCHEDULE:
        return (TriggerKind.SCHEDULE, trigger.cron, trigger.timezone)
    upstream = trigger.after_target
    assert upstream is not None
    return (TriggerKind.AFTER, upstream.kind.value, upstream.id)


def _explain(key: tuple[Any, ...]) -> str:
    if key[0] == TriggerKind.SCHEDULE:
        return f"schedule '{key[1]}' in {key[2]}"
    return f"after the same {key[1]}"


def _path(
    starts: dict[uuid.UUID, set[uuid.UUID]], source: uuid.UUID, goal: uuid.UUID
) -> list[uuid.UUID] | None:
    """The targets from `source` to `goal`, both in, following who starts whom; None when
    `source` does not lead to `goal`."""
    previous: dict[uuid.UUID, uuid.UUID | None] = {source: None}
    waiting = deque([source])
    while waiting:
        node = waiting.popleft()
        if node == goal:
            path = [node]
            while (before := previous[path[-1]]) is not None:
                path.append(before)
            return path[::-1]
        for after in starts.get(node, ()):
            if after not in previous:
                previous[after] = node
                waiting.append(after)
    return None
