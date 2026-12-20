from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.connections.models import Connection
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ingestions.execution import missing_tables
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.schemas import (
    IngestionCreate,
    IngestionSource,
    IngestionUpdate,
    PythonIngestionSource,
    VolumeIngestionSource,
    source_of,
    stored,
)
from control_plane.jobs.models import Job
from control_plane.paths import InvalidPathError
from control_plane.projects.models import Project
from control_plane.runs.models import Run
from control_plane.targets.execution import (
    check_starts_no_job,
    ensure_no_active_run,
    find_active_catalog,
    list_target_runs,
)
from control_plane.targets.registry import start_run
from control_plane.versions import service as versions
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import check_folder
from ternakdata_connectors import python as python_source
from ternakdata_connectors import volume as volume_source
from ternakdata_connectors.registry import connector


class IngestionService:
    """A project's ingestions and starting their runs, as the caller (`principal`) may use them.

    Owners define ingestions and publish the code of Python ones. Every member may see them
    and start runs: a run only refreshes the tables its owner chose, from the connection or
    volume its owner set, or runs the latest version of the code an owner published.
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
            source_kind=data.source.kind,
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
        given = data.model_fields_set
        if "connection" in given or data.source is not None:
            # What it reads is checked whole: a source of another kind may need another
            # connection, or none.
            source = data.source if data.source is not None else source_of(ingestion)
            if "connection" in given:
                connection = data.connection
            elif source.kind == volume_source.KIND or ingestion.connection is None:
                connection = None
            else:
                connection = ingestion.connection.slug
            reading = await self._reading(project, connection, source)
            ingestion.source_kind = source.kind
            ingestion.connection = reading.connection
            ingestion.source_volume = reading.volume
            ingestion.source = stored(source)
            await self._check_job_tables(ingestion)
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

    async def start_run(
        self, project_slug: str, slug: str, parameters: Mapping[str, Any] | None = None
    ) -> Run:
        """Queues a run. The orchestrator starts it once the ingestion's previous run has
        ended; its status tells how it goes."""
        ingestion = await self.get(project_slug, slug)
        if ingestion.workspace_code() is not None:
            await versions.check_runnable(self.session, ingestion)
        return await start_run(
            self.session, ingestion, parameters, started_by_id=self.principal.user_id
        )

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        ingestion = await self.get(project_slug, slug)
        return await list_target_runs(self.session, ingestion.id, limit)

    async def publish(self, project_slug: str, slug: str) -> TargetVersion:
        """Publishes a Python ingestion's workspace folder as the next version, which runs
        run from then on."""
        ingestion = await self.get(project_slug, slug, owner=True)
        return await versions.publish(self.session, ingestion, self.principal.user_id)

    async def changes(self, project_slug: str, slug: str) -> versions.Changes:
        """What publishing now would change."""
        ingestion = await self.get(project_slug, slug)
        return await versions.changes(self.session, ingestion)

    async def list_versions(self, project_slug: str, slug: str) -> Sequence[TargetVersion]:
        """The latest first."""
        ingestion = await self.get(project_slug, slug)
        return await versions.list_versions(self.session, ingestion)

    async def get_version(
        self, project_slug: str, slug: str, number: int
    ) -> tuple[TargetVersion, Sequence[TargetVersionFile]]:
        ingestion = await self.get(project_slug, slug)
        return await versions.get_version(self.session, ingestion, number)

    async def _check_job_tables(self, ingestion: Ingestion) -> None:
        jobs = await self.session.scalars(
            select(Job).where(Job.target_id == ingestion.id).order_by(Job.slug)
        )
        for job in jobs:
            missing = missing_tables(ingestion, job.parameters)
            if missing:
                raise ConflictError(
                    f"Job '{job.slug}' selects table {', '.join(missing)}, "
                    f"which is no longer in ingestion '{ingestion.slug}'"
                )

    async def _reading(
        self, project: Project, connection_slug: str | None, source: IngestionSource
    ) -> Reading:
        """What an ingestion of `source` reads: the connection named, or for a volume source
        the volume it names, and no connection. Python code may read a connection of any
        kind, or none."""
        if isinstance(source, PythonIngestionSource):
            _check_workspace_code(source)
            if connection_slug is None:
                return Reading(None, None)
            return Reading(await self._connection(project, connection_slug), None)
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
        elif source_kind == python_source.KIND:
            title, reads = python_source.TITLE, "rows"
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


def _check_workspace_code(source: PythonIngestionSource) -> None:
    """The folder and main file must be paths of the workspace."""
    try:
        WorkspaceSettings(kind="workspace", folder=source.folder, main=source.main)
    except ValidationError as error:
        problems = "; ".join(f"{e['loc'][0]}: {e['msg']}" for e in error.errors())
        raise InvalidRequestError(f"Not a workspace file: {problems}") from None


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
