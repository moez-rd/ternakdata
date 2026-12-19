from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.connections.models import Connection
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.schemas import (
    IngestionCreate,
    IngestionSource,
    IngestionUpdate,
    VolumeIngestionSource,
    source_of,
    stored,
)
from control_plane.jobs.models import Job
from control_plane.paths import InvalidPathError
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
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import check_folder
from ternakdata_connectors import volume as volume_source
from ternakdata_connectors.registry import connector


class IngestionService:
    """A project's ingestions and starting their runs, as the caller (`principal`) may use them.

    Owners define ingestions. Every member may see them and start runs: a run only
    refreshes the tables its owner chose, from the connection or volume its owner set.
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
        reading = await self._reading(project, data.connection, data.source)
        place = await self._place(
            project, data.source.kind, data.catalog, data.namespace, data.volume, data.folder
        )
        ingestion = Ingestion(
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            connection=reading.connection,
            source_volume=reading.volume,
            source=stored(data.source),
            catalog=place.catalog,
            namespace=place.namespace,
            volume=place.volume,
            folder=place.folder,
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
        if data.connection is not None or data.source is not None:
            # What it reads is checked whole: a source of another kind may need another
            # connection, or none.
            source = data.source if data.source is not None else source_of(ingestion)
            connection = data.connection
            if connection is None and ingestion.connection is not None:
                connection = ingestion.connection.slug
            if source.kind == volume_source.KIND and data.connection is None:
                connection = None
            reading = await self._reading(project, connection, source)
            ingestion.connection = reading.connection
            ingestion.source_volume = reading.volume
            ingestion.source = stored(source)
            await self._check_job_tables(ingestion)
        given = data.model_fields_set
        if given & {"connection", "source", "catalog", "namespace", "volume", "folder"}:
            # Where it writes is checked whole: a volume belongs to a namespace, and a
            # source of another kind may write tables instead of files.
            volume = ingestion.volume.name if ingestion.volume is not None else None
            place = await self._place(
                project,
                ingestion.source_kind,
                data.catalog or ingestion.catalog.slug,
                data.namespace or ingestion.namespace,
                data.volume if "volume" in given else volume,
                data.folder if data.folder is not None else ingestion.folder,
            )
            ingestion.catalog = place.catalog
            ingestion.namespace = place.namespace
            ingestion.volume = place.volume
            ingestion.folder = place.folder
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

    async def _reading(
        self, project: Project, connection_slug: str | None, source: IngestionSource
    ) -> Reading:
        """What an ingestion of `source` reads: the connection named, or for a volume source
        the volume it names, and no connection."""
        if isinstance(source, VolumeIngestionSource):
            if connection_slug is not None:
                raise InvalidRequestError("A volume source reads no connection: leave it out")
            return Reading(None, await self._source_volume(project, source.volume))
        if connection_slug is None:
            raise InvalidRequestError(f"A {source.kind} source needs a connection: name it")
        connection = await self._connection(project, connection_slug)
        _check_source(connection, source)
        return Reading(connection, None)

    async def _source_volume(self, project: Project, name: str) -> Volume:
        catalog_slug, namespace, volume_name = name.split(".")
        catalog = await find_active_catalog(self.session, project, catalog_slug)
        volume = await self.session.scalar(
            select(Volume).where(
                Volume.catalog_id == catalog.id,
                Volume.namespace == namespace,
                Volume.name == volume_name,
            )
        )
        if volume is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no volume {name}")
        return volume

    async def _place(
        self,
        project: Project,
        source_kind: str,
        catalog_slug: str,
        namespace: str,
        volume_name: str | None,
        folder: str,
    ) -> Place:
        """Where an ingestion of `source_kind` writes: tables of the namespace, or for a
        connector that reads files, a folder of a volume there, which must exist."""
        catalog = await find_active_catalog(self.session, project, catalog_slug)
        if source_kind == volume_source.KIND:
            title, reads = volume_source.TITLE, "rows"
        else:
            title, reads = connector(source_kind).title, connector(source_kind).reads
        if reads == "rows":
            if volume_name is not None or folder:
                raise InvalidRequestError(
                    f"{title} writes tables: an ingestion of it has no volume or folder"
                )
            return Place(catalog, namespace, None, "")
        if volume_name is None:
            raise InvalidRequestError(f"{title} copies files: name the volume to copy into")
        volume = await self.session.scalar(
            select(Volume).where(
                Volume.catalog_id == catalog.id,
                Volume.namespace == namespace,
                Volume.name == volume_name,
            )
        )
        if volume is None:
            raise InvalidRequestError(
                f"Catalog '{catalog.slug}' has no volume {namespace}.{volume_name}"
            )
        try:
            checked = check_folder(folder)
        except InvalidPathError as exc:
            raise InvalidRequestError(f"folder: {exc}") from None
        return Place(catalog, namespace, volume, checked)

    async def _connection(self, project: Project, slug: str) -> Connection:
        connection = await self.session.scalar(
            select(Connection).where(Connection.project_id == project.id, Connection.slug == slug)
        )
        if connection is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no connection '{slug}'")
        return connection

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


@dataclass(frozen=True)
class Reading:
    """What an ingestion reads: a connection, or a volume's files."""

    connection: Connection | None
    volume: Volume | None


@dataclass(frozen=True)
class Place:
    """Where an ingestion writes."""

    catalog: Catalog
    namespace: str
    volume: Volume | None
    # As check_folder gives it; "" without a volume.
    folder: str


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
    if lacking := kind.lacking(source):
        raise InvalidRequestError(lacking)
