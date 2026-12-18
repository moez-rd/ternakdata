from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.connections.models import Connection
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.schemas import (
    IngestionCreate,
    IngestionSource,
    IngestionUpdate,
    stored,
)
from control_plane.jobs.models import Job
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import Run
from control_plane.runs.schemas import IngestionRunRequest
from control_plane.targets.helpers import (
    check_starts_no_job,
    ensure_no_active_run,
    find_active_catalog,
    list_target_runs,
)
from ternakdata_connectors.registry import connector


class IngestionService:
    """A project's ingestions and starting their runs, as the caller (`principal`) may use them.

    Owners define ingestions. Every member may see them and start runs: a run only
    refreshes the tables its owner chose, with the connection its owner set.
    """

    def __init__(self, session: AsyncSession, principal: Principal) -> None:
        self.session = session
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Ingestion]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Ingestion).where(Ingestion.project_id == project.id).order_by(Ingestion.slug)
        )
        return result.all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Ingestion:
        project = await self._project(project_slug, owner=owner)
        ingestion = await self.session.scalar(
            select(Ingestion).where(Ingestion.project_id == project.id, Ingestion.slug == slug)
        )
        if ingestion is None:
            raise NotFoundError(f"Ingestion '{slug}' not found in project '{project_slug}'")
        return ingestion

    async def create(self, project_slug: str, data: IngestionCreate) -> Ingestion:
        project = await self._project(project_slug, owner=True)
        connection = await self._connection(project, data.connection)
        _check_source(connection, data.source)
        ingestion = Ingestion(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            connection=connection,
            source=stored(data.source),
            catalog=await find_active_catalog(self.session, project, data.catalog),
            namespace=data.namespace,
        )
        self.session.add(ingestion)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        return ingestion

    async def update(self, project_slug: str, slug: str, data: IngestionUpdate) -> Ingestion:
        ingestion = await self.get(project_slug, slug, owner=True)
        project = await self.session.get_one(Project, ingestion.project_id)
        if data.display_name is not None:
            ingestion.display_name = data.display_name
        if data.connection is not None:
            connection = await self._connection(project, data.connection)
            if data.source is None:
                _check_kind(connection, ingestion.connection.kind)
            ingestion.connection = connection
        if data.source is not None:
            _check_source(ingestion.connection, data.source)
            ingestion.source = stored(data.source)
            await self._check_job_tables(ingestion)
        if data.catalog is not None:
            ingestion.catalog = await find_active_catalog(self.session, project, data.catalog)
        if data.namespace is not None:
            ingestion.namespace = data.namespace
        ingestion.updated_at = func.now()
        await self.session.commit()
        return ingestion

    async def delete(self, project_slug: str, slug: str) -> None:
        ingestion = await self.get(project_slug, slug, owner=True)
        await ensure_no_active_run(self.session, ingestion)
        await check_starts_no_job(self.session, ingestion)
        await self.session.delete(ingestion)
        await self.session.commit()

    async def start_run(self, project_slug: str, slug: str, request: IngestionRunRequest) -> Run:
        """Queues a run. The orchestrator starts it once the ingestion's previous run has
        ended; its status tells how it goes."""
        ingestion = await self.get(project_slug, slug)
        if request.tables is not None:
            known = set(ingestion.table_names)
            unknown = sorted(set(request.tables) - known)
            if unknown:
                raise InvalidRequestError(f"Ingestion '{slug}' has no table {', '.join(unknown)}")
        run = Run(
            target=ingestion,
            parameters=request.model_dump(exclude_none=True),
            started_by_id=self.principal.user_id,
        )
        return await queue.enqueue(
            self.session, run, already_queued=f"Ingestion '{slug}' already has a run waiting"
        )

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        ingestion = await self.get(project_slug, slug)
        return await list_target_runs(self.session, ingestion.id, limit)

    async def _check_job_tables(self, ingestion: Ingestion) -> None:
        known = set(ingestion.table_names)
        jobs = await self.session.scalars(
            select(Job).where(Job.target_id == ingestion.id).order_by(Job.slug)
        )
        for job in jobs:
            selected = job.parameters.get("tables")
            if selected:
                missing = sorted(set(selected) - known)
                if missing:
                    raise ConflictError(
                        f"Job '{job.slug}' selects table {', '.join(missing)}, "
                        f"which is no longer in ingestion '{ingestion.slug}'"
                    )

    async def _connection(self, project: Project, slug: str) -> Connection:
        connection = await self.session.scalar(
            select(Connection).where(Connection.project_id == project.id, Connection.slug == slug)
        )
        if connection is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no connection '{slug}'")
        return connection

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def _check_kind(connection: Connection, kind: str) -> None:
    """The source, of `kind`, must be what the connection's connector reads."""
    if kind != connection.kind:
        raise InvalidRequestError(
            f"Connection '{connection.slug}' is {connection.kind}: the source must be too"
        )


def _check_source(connection: Connection, source: IngestionSource) -> None:
    """The source must be of the connection's kind, and ask only what its connector can."""
    _check_kind(connection, source.kind)
    kind = connector(connection.kind)
    if kind.reads == "files":
        raise InvalidRequestError(f"{kind.title} copies files, which ingestions cannot load yet")
    if lacking := kind.lacking(source):
        raise InvalidRequestError(lacking)
