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
from control_plane.jobs.models import Job, JobTrigger, TriggerKind
from control_plane.jobs.schemas import AfterTrigger, JobCreate, JobUpdate, ScheduleTrigger, Trigger
from control_plane.pipelines.models import Pipeline
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import Run, RunCause, RunStatus
from control_plane.runs.schemas import PipelineRunRequest, TransformationRunRequest
from control_plane.transformations.models import Transformation

Target = Pipeline | Transformation
# A target in the graph of after triggers: its kind and id.
Node = tuple[str, uuid.UUID]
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
        if data.pipeline is not None:
            target: Target = await self._pipeline(project, data.pipeline)
        else:
            assert data.transformation is not None
            target = await self._transformation(project, data.transformation)
        job = Job(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            pipeline=target if isinstance(target, Pipeline) else None,
            transformation=target if isinstance(target, Transformation) else None,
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
        target = _target(job)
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
        target = _target(job)
        run = Run(
            pipeline_id=job.pipeline_id,
            transformation_id=job.transformation_id,
            job_id=job.id,
            cause=RunCause.MANUAL,
            parameters=job.parameters,
        )
        return await queue.enqueue(
            self.session, run, already_queued=f"{_describe(target)} already has a run waiting"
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
                    kind=TriggerKind.SCHEDULE, cron=item.cron, timezone=item.timezone
                )
            else:
                upstream = await self._upstream(project, item)
                upstreams.append(upstream)
                trigger = JobTrigger(
                    kind=TriggerKind.AFTER,
                    after_pipeline=upstream if isinstance(upstream, Pipeline) else None,
                    after_transformation=(
                        upstream if isinstance(upstream, Transformation) else None
                    ),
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
        # Who starts whom, by the other jobs' after triggers. Without a loop so far, as
        # every change was checked.
        rows = await self.session.execute(
            select(
                Job.pipeline_id,
                Job.transformation_id,
                JobTrigger.after_pipeline_id,
                JobTrigger.after_transformation_id,
            )
            .join(JobTrigger, JobTrigger.job_id == Job.id)
            .where(
                Job.project_id == project.id,
                Job.id != job.id,
                JobTrigger.kind == TriggerKind.AFTER,
            )
        )
        starts: dict[Node, set[Node]] = {}
        for pipeline_id, transformation_id, after_pipeline_id, after_transformation_id in rows:
            starts.setdefault(_id_node(after_pipeline_id, after_transformation_id), set()).add(
                _id_node(pipeline_id, transformation_id)
            )
        names = {_node(target): _describe(target)} | {_node(u): _describe(u) for u in upstreams}
        for upstream in upstreams:
            path = _path(starts, _node(target), _node(upstream))
            if path is None:
                continue
            for node in path:
                if node not in names:
                    names[node] = await self._describe_node(node)
            loop = [_node(upstream), *path]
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

    async def _upstream(self, project: Project, trigger: AfterTrigger) -> Target:
        if trigger.pipeline is not None:
            return await self._pipeline(project, trigger.pipeline)
        assert trigger.transformation is not None
        return await self._transformation(project, trigger.transformation)

    async def _pipeline(self, project: Project, slug: str) -> Pipeline:
        pipeline = await self.session.scalar(
            select(Pipeline).where(Pipeline.project_id == project.id, Pipeline.slug == slug)
        )
        if pipeline is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no pipeline '{slug}'")
        return pipeline

    async def _transformation(self, project: Project, slug: str) -> Transformation:
        transformation = await self.session.scalar(
            select(Transformation).where(
                Transformation.project_id == project.id, Transformation.slug == slug
            )
        )
        if transformation is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no transformation '{slug}'")
        return transformation

    async def _describe_node(self, node: Node) -> str:
        kind, id_ = node
        model = Pipeline if kind == "pipeline" else Transformation
        return _describe(await self.session.get_one(model, id_))

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _target(job: Job) -> Target:
    target = job.pipeline or job.transformation
    assert target is not None
    return target


def _parameters(target: Target, parameters: dict[str, Any]) -> dict[str, Any]:
    """The parameters checked for the target, as its run requests take them."""
    try:
        if isinstance(target, Pipeline):
            request = PipelineRunRequest.model_validate(parameters)
            known = set(target.table_names)
            unknown = sorted(set(request.tables or []) - known)
            if unknown:
                raise InvalidRequestError(
                    f"Pipeline '{target.slug}' has no table {', '.join(unknown)}"
                )
            return request.model_dump(exclude_none=True)
        return TransformationRunRequest.model_validate(parameters).model_dump()
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'parameters'}: {e['msg']}"
            for e in error.errors()
        )
        raise InvalidRequestError(
            f"Not valid parameters for {_describe(target)}: {problems}"
        ) from None


def _node(target: Target) -> Node:
    return ("pipeline" if isinstance(target, Pipeline) else "transformation", target.id)


def _id_node(pipeline_id: uuid.UUID | None, transformation_id: uuid.UUID | None) -> Node:
    if pipeline_id is not None:
        return ("pipeline", pipeline_id)
    assert transformation_id is not None
    return ("transformation", transformation_id)


def _key(trigger: JobTrigger) -> tuple[Any, ...]:
    """What makes two triggers the same."""
    if trigger.kind == TriggerKind.SCHEDULE:
        return (TriggerKind.SCHEDULE, trigger.cron, trigger.timezone)
    upstream = trigger.after_pipeline or trigger.after_transformation
    assert upstream is not None
    return (TriggerKind.AFTER, _node(upstream))


def _explain(key: tuple[Any, ...]) -> str:
    if key[0] == TriggerKind.SCHEDULE:
        return f"schedule '{key[1]}' in {key[2]}"
    return f"after the same {key[1][0]}"


def _describe(target: Target) -> str:
    kind = "Pipeline" if isinstance(target, Pipeline) else "Transformation"
    return f"{kind} '{target.slug}'"


def _path(starts: dict[Node, set[Node]], source: Node, goal: Node) -> list[Node] | None:
    """The targets from `source` to `goal`, both in, following who starts whom; None when
    `source` does not lead to `goal`."""
    previous: dict[Node, Node | None] = {source: None}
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


async def check_starts_no_job(session: AsyncSession, target: Target) -> None:
    """Refuses to go on while the after triggers of other targets' jobs point at
    `target`: deleting it would take those triggers away unseen."""
    upstream = (
        JobTrigger.after_pipeline_id
        if isinstance(target, Pipeline)
        else JobTrigger.after_transformation_id
    )
    own = Job.pipeline_id if isinstance(target, Pipeline) else Job.transformation_id
    slugs = (
        await session.scalars(
            select(Job.slug)
            .join(JobTrigger, JobTrigger.job_id == Job.id)
            .where(upstream == target.id, own.is_distinct_from(target.id))
            .distinct()
            .order_by(Job.slug)
        )
    ).all()
    if slugs:
        raise ConflictError(
            f"{_describe(target)} starts jobs {', '.join(slugs)}: remove their after "
            "triggers on it first"
        )
