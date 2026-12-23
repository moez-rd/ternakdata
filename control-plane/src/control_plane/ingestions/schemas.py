from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from control_plane.access import UsableAccounts
from control_plane.grants.schemas import MissingGrantRead
from control_plane.ids import NamedRef, ShortId, short_id
from control_plane.ingestions.models import Ingestion
from control_plane.projects.schemas import DisplayName
from control_plane.targets.schemas import (
    MISSING_GRANTS,
    RUN_AS,
    RUN_AS_ID,
    USE_PERMISSION,
    CatalogName,
)
from control_plane.users.schemas import RunAsRead
from control_plane.volumes.paths import logical_path
from control_plane.volumes.schemas import VolumeName
from ternakdata_connectors.base import Source
from ternakdata_connectors.python import PythonSource
from ternakdata_connectors.registry import READERS, variants
from ternakdata_connectors.types import Identifier
from ternakdata_connectors.volume import VolumeSource

# A folder in a volume, checked in the service as volumes/paths.py checks folders.
Folder = Annotated[str, Field(max_length=900)]
VOLUME = "For a connector that reads files: the volume, in the namespace, to copy them into"
FOLDER = "The folder in the volume they go below, such as landing/shop. Empty: the volume"
# catalog.namespace.volume: a catalog's name in SQL, a namespace and a volume name.
VolumeReference = Annotated[
    str, Field(pattern=r"^[a-z][a-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*\.[a-z_][a-z0-9_]*$")
]


class VolumeIngestionSource(VolumeSource):
    """Files of a volume of the project, each set loaded into a table. No connection."""

    kind: Literal["volume"]
    volume: VolumeReference = Field(
        description="The volume to read, as catalog.namespace.volume, in any catalog of the project"
    )


class PythonIngestionSource(PythonSource):
    """A dlt source the ingestion's own code gives, from a published version of a folder of
    a shared workspace of the project. With a connection of any kind, or none."""

    kind: Literal["python"]
    workspace_id: str = Field(description="The shared workspace of the project its code is in")


if TYPE_CHECKING:

    class IngestionSource(Source):
        kind: str

else:
    # PostgresIngestionSource, RestApiIngestionSource, ...: the Source of a connector that
    # reads, with its kind; VolumeIngestionSource and PythonIngestionSource.
    IngestionSource = variants(
        lambda connector: connector.source,
        "IngestionSource",
        extra=[VolumeIngestionSource, PythonIngestionSource],
        connectors=READERS,
    )

_INGESTION_SOURCE: TypeAdapter[IngestionSource] = TypeAdapter(IngestionSource)


def source_of(ingestion: Ingestion) -> IngestionSource:
    """The ingestion's source, with its kind and, for a volume, the volume's name now, for
    Python its workspace."""
    data = {"kind": ingestion.source_kind} | ingestion.source
    if ingestion.source_volume is not None:
        data["volume"] = ingestion.source_volume.full_name
    if ingestion.workspace is not None:
        data["workspace_id"] = short_id(ingestion.workspace.id)
    return _INGESTION_SOURCE.validate_python(data)


def target_of(ingestion: Ingestion) -> str:
    """Where it writes, as people name it: catalog.namespace, or a volume folder's logical
    path."""
    volume = ingestion.volume
    if volume is None:
        return f"{ingestion.catalog.sql_name}.{ingestion.namespace}"
    return logical_path(volume.catalog.sql_name, volume.namespace, volume.name, ingestion.folder)


def stored(source: IngestionSource) -> dict[str, Any]:
    """The source as ingestions.source keeps it: without the kind, which is its connection's,
    the volume, which source_volume_id keeps, or the workspace, which targets.workspace_id
    keeps."""
    return source.model_dump(exclude={"kind", "volume", "workspace_id"})


class IngestionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    connection_id: ShortId | None = Field(
        default=None,
        description="A connection of the project: of the source's kind, or of any "
        "kind for python, whose code gets its settings and secret. None for a volume source",
    )
    source: IngestionSource = Field(
        description="What to read: of the connection's kind, of kind volume, or of kind "
        "python: code that gives a dlt source"
    )
    catalog: CatalogName = Field(description="Name in SQL of a catalog of the project, to write to")
    namespace: Identifier = Field(
        description="For tables, created on the first run if it does not exist. For files, "
        "the volume's"
    )
    volume: VolumeName | None = Field(default=None, description=VOLUME)
    folder: Folder = Field(default="", description=FOLDER)
    run_as_id: ShortId = Field(description=RUN_AS_ID)


class IngestionUpdate(BaseModel):
    """Only what is given changes. A new namespace, catalog, volume or folder starts
    over: the first run there copies everything again. A connection of another kind needs
    a new source; so does a volume source, which takes no connection. A connection given
    as null leaves a python source without one."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    connection_id: ShortId | None = None
    source: IngestionSource | None = None
    catalog: CatalogName | None = None
    namespace: Identifier | None = None
    volume: VolumeName | None = None
    folder: Folder | None = None
    run_as_id: ShortId | None = None


class IngestionRead(BaseModel):
    id: ShortId
    display_name: str
    connection: NamedRef | None = Field(description="None for a volume source")
    source: IngestionSource
    tables: list[str] = Field(
        description="What it writes, one per item of its source: tables, or for files the "
        "folders below the volume's folder. Empty for python: its code names them"
    )
    published_version: int | None = Field(
        description="For python, the latest version of its code, which runs run. Null until "
        "an owner publishes one, and for other sources"
    )
    catalog: str
    namespace: str
    volume: str | None = Field(description=VOLUME)
    folder: str = Field(description=FOLDER)
    run_as: RunAsRead = Field(description=RUN_AS)
    use_permission: bool = Field(description=USE_PERMISSION)
    missing_grants: list[MissingGrantRead] = Field(description=MISSING_GRANTS)
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(
        cls, ingestion: Ingestion, usable: UsableAccounts, missing_grants: list[MissingGrantRead]
    ) -> Self:
        source = source_of(ingestion)
        return cls(
            id=short_id(ingestion.id),
            display_name=ingestion.display_name,
            connection=NamedRef.model_validate(ingestion.connection)
            if ingestion.connection is not None
            else None,
            source=source,
            tables=source.table_names,
            published_version=ingestion.published_version
            if ingestion.workspace_code() is not None
            else None,
            catalog=ingestion.catalog.sql_name,
            namespace=ingestion.namespace,
            volume=ingestion.volume.name if ingestion.volume is not None else None,
            folder=ingestion.folder,
            run_as=RunAsRead.model_validate(ingestion.run_as),
            use_permission=ingestion.run_as_id in usable,
            missing_grants=missing_grants,
            created_at=ingestion.created_at,
            updated_at=ingestion.updated_at,
        )
