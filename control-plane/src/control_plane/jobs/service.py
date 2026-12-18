import uuid
from collections import deque
from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ingestions.models import Ingestion
from control_plane.jobs.models import Job, JobTrigger, TriggerKind
from control_plane.jobs.schemas import JobCreate, JobUpdate, ScheduleTrigger, Trigger
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import Run, RunCause, RunStatus
from control_plane.runs.schemas import IngestionRunRequest
from control_plane.targets.models import Target
from control_plane.targets.schemas import TargetRef
from control_plane.transformations.models import Transformation
from control_plane.transformations.service import run_request

type _TriggerList = list[JobTrigger]


class JobService:
    """A project's jobs, as the caller (`principal`) may use them.

    Owners define jobs. Every member may see them and run one now, as they may run their
    targets. The orchestrator fires their triggers and retries their failed runs.
    """

    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Job]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Job).where(Job.project_id == project.id).order_by(Job.slug)
        )
        return result.unique().all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Job:
        project = await self._project(project_slug, owner=owner)
        job = await self.session.scalar(
            select(Job).where(Job.project_id == project.id, Job.slug == slug)
        )
        if job is None:
            raise NotFoundError(f"Job '{slug}' not found in project '{project_slug}'")
        return job

    async def create(self, project_slug: str, data: JobCreate) -> Job:
        project = await self._project(project_slug, owner=True)
        target = await self._find_target(project, data.target)
        job = Job(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            target=target,
            parameters=_parameters(target, data.parameters),
            retries=data.retries,
            retry_delay_seconds=data.retry_delay_seconds,
            enabled=data.enabled,
            triggers=[],
        )
        job.triggers = await self._triggers(project, job, target, [], data.triggers)
        self.session.add(job)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        return job

    async def update(self, project_slug: str, slug: str, data: JobUpdate) -> Job:
        job = await self.get(project_slug, slug, owner=True)
        project = await self.session.get_one(Project, job.project_id)
        target = job.target
        if data.display_name is not None:
            job.display_name = data.display_name
        if data.parameters is not None:
            job.parameters = _parameters(target, data.parameters)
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
        await self.session.commit()
        return job

    async def delete(self, project_slug: str, slug: str) -> None:
        """Deletes the job. Its runs stay in its target's history; those that still wait
        are cancelled."""
        job = await self.get(project_slug, slug, owner=True)
        await self._cancel_waiting_runs(job)
        await self.session.delete(job)
        await self.session.commit()

    async def start_run(self, project_slug: str, slug: str) -> Run:
        """Queues a run of the job's target with the job's parameters, as if a trigger had
        fired; a disabled job too. A failed run is retried as the job says."""
        job = await self.get(project_slug, slug)
        run = Run(
            target=job.target,
            job_id=job.id,
            cause=RunCause.MANUAL,
            parameters=job.parameters,
            started_by_id=self.principal.user_id,
        )
        return await queue.enqueue(
            self.session, run, already_queued=f"{job.target.label} already has a run waiting"
        )

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        job = await self.get(project_slug, slug)
        result = await self.session.scalars(
            select(Run)
            .where(Run.job_id == job.id)
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(limit)
        )
        return result.all()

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
                Target.slug == ref.slug,
            )
        )
        if target is None:
            raise InvalidRequestError(
                f"Project '{project.slug}' has no {ref.kind.value} '{ref.slug}'"
            )
        return target

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _parameters(target: Target, parameters: dict[str, Any]) -> dict[str, Any]:
    """The parameters checked for the target, as its run requests take them."""
    try:
        match target:
            case Ingestion() as ingestion:
                request = IngestionRunRequest.model_validate(parameters)
                known = set(ingestion.table_names)
                unknown = sorted(set(request.tables or []) - known)
                if unknown:
                    raise InvalidRequestError(
                        f"Ingestion '{ingestion.slug}' has no table {', '.join(unknown)}"
                    )
                return request.model_dump(exclude_none=True)
            case Transformation() as transformation:
                return run_request(transformation, parameters)
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'parameters'}: {e['msg']}"
            for e in error.errors()
        )
        raise InvalidRequestError(f"Not valid parameters for {target.label}: {problems}") from None
    raise InvalidRequestError(f"Unsupported target kind: {target.kind}")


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
