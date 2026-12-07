import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.connections.models import Connection
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.jobs.service import check_starts_no_job
from control_plane.pipelines.models import Pipeline
from control_plane.pipelines.schemas import PipelineCreate, PipelineSource, PipelineUpdate
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import ACTIVE_STATUSES, Run, RunLog
from control_plane.runs.schemas import PipelineRunRequest


class PipelineService:
    """A project's pipelines and their runs, as the caller (`principal`) may use them.

    Owners define pipelines. Every member may see them, and start and stop runs: a run
    only refreshes the tables its owner chose, with the connection its owner set.
    """

    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Pipeline]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Pipeline).where(Pipeline.project_id == project.id).order_by(Pipeline.slug)
        )
        return result.all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Pipeline:
        project = await self._project(project_slug, owner=owner)
        pipeline = await self.session.scalar(
            select(Pipeline).where(Pipeline.project_id == project.id, Pipeline.slug == slug)
        )
        if pipeline is None:
            raise NotFoundError(f"Pipeline '{slug}' not found in project '{project_slug}'")
        return pipeline

    async def create(self, project_slug: str, data: PipelineCreate) -> Pipeline:
        project = await self._project(project_slug, owner=True)
        connection = await self._connection(project, data.connection)
        _check_kind(connection, data.source)
        pipeline = Pipeline(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            connection=connection,
            source=data.source.model_dump(),
            catalog=await self._catalog(project, data.catalog),
            namespace=data.namespace,
        )
        self.session.add(pipeline)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        return pipeline

    async def update(self, project_slug: str, slug: str, data: PipelineUpdate) -> Pipeline:
        pipeline = await self.get(project_slug, slug, owner=True)
        project = await self.session.get_one(Project, pipeline.project_id)
        if data.display_name is not None:
            pipeline.display_name = data.display_name
        if data.connection is not None:
            pipeline.connection = await self._connection(project, data.connection)
        if data.source is not None:
            pipeline.source = data.source.model_dump()
        _check_kind(pipeline.connection, pipeline.source)
        if data.catalog is not None:
            pipeline.catalog = await self._catalog(project, data.catalog)
        if data.namespace is not None:
            pipeline.namespace = data.namespace
        await self.session.commit()
        return pipeline

    async def delete(self, project_slug: str, slug: str) -> None:
        pipeline = await self.get(project_slug, slug, owner=True)
        if await self._active_run(pipeline) is not None:
            raise ConflictError(f"Pipeline '{slug}' has a run in progress: wait for it to end")
        await check_starts_no_job(self.session, pipeline)
        await self.session.delete(pipeline)
        await self.session.commit()

    async def start_run(self, project_slug: str, slug: str, request: PipelineRunRequest) -> Run:
        """Queues a run. The orchestrator starts it once the pipeline's previous run has
        ended; its status tells how it goes."""
        pipeline = await self.get(project_slug, slug)
        if request.tables is not None:
            known = set(pipeline.table_names)
            unknown = sorted(set(request.tables) - known)
            if unknown:
                raise InvalidRequestError(f"Pipeline '{slug}' has no table {', '.join(unknown)}")
        run = Run(pipeline_id=pipeline.id, parameters=request.model_dump(exclude_none=True))
        return await queue.enqueue(
            self.session, run, already_queued=f"Pipeline '{slug}' already has a run waiting"
        )

    async def cancel_run(self, project_slug: str, slug: str, run_id: uuid.UUID) -> Run:
        """Cancels a queued run, or asks a running one to stop."""
        return await queue.cancel(self.session, await self.get_run(project_slug, slug, run_id))

    async def run_logs(
        self, project_slug: str, slug: str, run_id: uuid.UUID, *, after: int, limit: int
    ) -> Sequence[RunLog]:
        run = await self.get_run(project_slug, slug, run_id)
        return await queue.logs(self.session, run, after=after, limit=limit)

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        pipeline = await self.get(project_slug, slug)
        result = await self.session.scalars(
            select(Run)
            .where(Run.pipeline_id == pipeline.id)
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(limit)
        )
        return result.all()

    async def get_run(self, project_slug: str, slug: str, run_id: uuid.UUID) -> Run:
        pipeline = await self.get(project_slug, slug)
        run = await self.session.scalar(
            select(Run).where(Run.id == run_id, Run.pipeline_id == pipeline.id)
        )
        if run is None:
            raise NotFoundError(f"Run {run_id} not found in pipeline '{slug}'")
        return run

    async def _active_run(self, pipeline: Pipeline) -> Run | None:
        return await self.session.scalar(
            select(Run).where(Run.pipeline_id == pipeline.id, Run.status.in_(ACTIVE_STATUSES))
        )

    async def _connection(self, project: Project, slug: str) -> Connection:
        connection = await self.session.scalar(
            select(Connection).where(Connection.project_id == project.id, Connection.slug == slug)
        )
        if connection is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no connection '{slug}'")
        return connection

    async def _catalog(self, project: Project, slug: str) -> Catalog:
        catalog = await self.session.scalar(
            select(Catalog).where(Catalog.project_id == project.id, Catalog.slug == slug)
        )
        if catalog is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no catalog '{slug}'")
        if catalog.status != CatalogStatus.ACTIVE:
            raise InvalidRequestError(f"Catalog '{slug}' is not active")
        return catalog

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _check_kind(connection: Connection, source: PipelineSource | dict[str, object]) -> None:
    kind = source.kind if not isinstance(source, dict) else source["kind"]
    if kind != connection.kind:
        raise InvalidRequestError(
            f"Connection '{connection.slug}' is {connection.kind}: the source must be too"
        )
