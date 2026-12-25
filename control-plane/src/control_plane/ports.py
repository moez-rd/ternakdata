"""Output ports: the outside systems the services drive, described from their side.

Adapters: lakekeeper/client.py implements CatalogServer, s3/client.py ObjectStorage,
volumes/storage.py VolumeStorage and spark/engine.py QueryEngine. main.py builds a Runtime
with the real adapters; tests build one with in-memory fakes. A connection reaches its
system through its connector's Probe (ternakdata_connectors), which Runtime.probes holds
the same way.
"""

from collections.abc import AsyncIterator, Mapping, Sequence, Set
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal, NamedTuple, Protocol
from uuid import UUID

from control_plane.errors import (
    AppError,
    ConflictError,
    InvalidRequestError,
    NotFoundError,
    UpstreamError,
)
from control_plane.issuer.subjects import Access, ProjectSubject, SubjectRole


class CatalogServerError(UpstreamError):
    """The catalog server could not complete a request. The message is safe to show to users."""


class CatalogServerUnreachableError(CatalogServerError):
    """The catalog server did not answer."""


class CatalogNotEmptyError(ConflictError):
    """The catalog still holds namespaces or tables, so it cannot be deleted."""


class NamespaceNotEmptyError(ConflictError):
    """The namespace still holds tables or namespaces, so it cannot be dropped."""


class CatalogObjectNotFoundError(NotFoundError):
    """A namespace or table does not exist in the catalog."""


# A namespace can be nested, so it is a path: ("sales", "bronze") is sales.bronze in SQL.
Namespace = tuple[str, ...]


@dataclass(frozen=True)
class Column:
    name: str
    # Iceberg type, e.g. "long", "decimal(10, 2)", "list<string>", "struct<a: int>".
    type: str
    required: bool
    doc: str | None


@dataclass(frozen=True)
class Snapshot:
    id: int
    committed_at: datetime
    operation: str | None  # append, overwrite, delete, replace
    total_records: int | None


@dataclass(frozen=True)
class Table:
    """What a table holds and how it is laid out, from its current Iceberg metadata."""

    namespace: Namespace
    name: str
    location: str
    format_version: int
    columns: Sequence[Column]
    # Partition fields as in Spark SQL: "region", "day(created_at)", "bucket[16](id)".
    partitioning: Sequence[str]
    current_snapshot: Snapshot | None
    snapshot_count: int
    properties: Mapping[str, str]


@dataclass(frozen=True)
class StoredObject:
    """A table or view as it is stored now: the files that say what it is."""

    kind: Literal["table", "view"]
    metadata_file: str
    # The files that a table's current snapshot is made of are named there, by manifests that it
    # names. None for a view, and for a table that never held anything.
    manifest_list: str | None = None


class ObjectStorageError(UpstreamError):
    """The object storage could not complete a request. The message is safe to show to users."""


class ObjectStorageUnreachableError(ObjectStorageError):
    """The object storage did not answer."""


class StoredFileError(AppError):
    """The file at `location` is missing, or the object storage cannot read it."""

    def __init__(self, location: str, problem: str) -> None:
        super().__init__(f"{location} {problem}")
        self.location = location


class AccessFix(NamedTuple):
    """Something on the catalog server that was not as asked, and is now."""

    given: bool  # else taken away
    right: str  # as the catalog server calls it
    holder: str  # a subject or a role

    def __str__(self) -> str:
        if self.given:
            return f"gave {self.right} to {self.holder}"
        return f"took {self.right} from {self.holder}"


class CatalogServer(Protocol):
    """The service that hosts our catalogs (Lakekeeper). Each project has its own project there."""

    async def create_project(self, project_id: UUID, name: str) -> str:
        """Create the catalog server project for `project_id` and return its id there.

        Idempotent: if a previous attempt already created it, return the existing id.
        """
        ...

    async def delete_project(self, project_id: UUID) -> None:
        """Delete the catalog server project for `project_id`, if there is one.

        Its roles and its subjects go with it. Idempotent: a missing project is not an error.
        Keyed by our project id, not the catalog server's id, so a project whose creation
        timed out can still be cleaned up.
        """
        ...

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        """Create catalog `catalog_id` in the project, storing its data in `bucket`.

        `name` is the name engines use for the catalog. Its access is managed: whoever
        owns a table or namespace in it cannot grant access to it. Idempotent: an existing
        catalog with this id only gets managed access, if it lacks it.
        """
        ...

    async def delete_catalog(self, catalog_id: UUID) -> None:
        """Delete the catalog, if there is one. Its data in the bucket is not touched.

        Idempotent. Raises CatalogNotEmptyError while it still holds namespaces or tables.
        """
        ...

    async def manage_access(self, catalog_id: UUID) -> bool:
        """Make the catalog's access managed (`create_catalog`). Returns whether it was not."""
        ...

    async def set_role_members(
        self, role: SubjectRole, members: Set[ProjectSubject]
    ) -> list[AccessFix]:
        """Make `members`, and no other subject, the members of `role`. It is made if it is not
        there. Works at once, also for tokens issued before. Idempotent."""
        ...

    async def delete_role(self, role: SubjectRole) -> None:
        """Delete the role, with all it is given. Works at once, also for tokens issued before.
        Idempotent."""
        ...

    async def set_roles(
        self, project_id: UUID, members: Mapping[SubjectRole, Set[ProjectSubject]]
    ) -> list[AccessFix]:
        """Make these the only roles of the project, with only these members, and leave nobody
        a right on the project as a whole or over its roles. Idempotent."""
        ...

    async def find_object(
        self, catalog_id: UUID, namespace: Namespace = (), table: str | None = None
    ) -> str | None:
        """Where the catalog, the namespace or the table or view in it is on the catalog server,
        for `set_access`. None if nothing has that name; case does not matter in names.

        An object keeps its place when it is renamed. Another one that takes its name has a
        place of its own.
        """
        ...

    async def list_objects(self, catalog_id: UUID) -> dict[str, tuple[Namespace, str | None]]:
        """Every namespace, table and view of the catalog, by its place (`find_object`): the
        namespace, and the table's or view's name in it. An object that is made or dropped
        meanwhile may be missing."""
        ...

    async def set_access(
        self, place: str, access: Mapping[ProjectSubject | SubjectRole, Access]
    ) -> list[AccessFix]:
        """Make `access` all that anyone but the control plane is given on the object at
        `place`, and so on what it holds: being its creator gives nothing more. A role is made
        if it is not there. Works at once, also for tokens issued before. Idempotent: an
        object that is gone took its access with it."""
        ...

    async def forget_subject(self, subject: str) -> None:
        """Delete the subject, with all it has: access, roles, being an operator, and its
        ownership of what it created, which gives access without a grant. Works at once, also
        for tokens issued before. Idempotent."""
        ...

    async def forget_others(self, subjects: Set[str]) -> list[str]:
        """Delete every subject but these and the control plane, as `forget_subject` does.
        Returns whom."""
        ...

    async def set_operators(self, subjects: Set[str]) -> list[AccessFix]:
        """Make `subjects`, and nobody else but the control plane, those who may do everything
        on the catalog server. Idempotent."""
        ...

    async def add_operator(self, subject: str) -> None:
        """Make `subject` one of them too. Idempotent."""
        ...

    async def create_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        """Create the namespace. Idempotent: an existing one is left as it is."""
        ...

    async def drop_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        """Drop the namespace. Idempotent: a missing one is no error.

        Raises NamespaceNotEmptyError while it still holds tables or namespaces.
        """
        ...

    async def list_namespaces(self, catalog_id: UUID, parent: Namespace = ()) -> list[Namespace]:
        """The namespaces directly below `parent`; the top level when it is empty.

        Raises CatalogObjectNotFoundError when `parent` does not exist.
        """
        ...

    async def list_tables(self, catalog_id: UUID, namespace: Namespace) -> list[str]:
        """The names of the tables in `namespace`, not in its children.

        Raises CatalogObjectNotFoundError when the namespace does not exist.
        """
        ...

    async def load_table(self, catalog_id: UUID, namespace: Namespace, name: str) -> Table:
        """The table's current metadata. Raises CatalogObjectNotFoundError when it is missing."""
        ...

    async def find_stored(
        self, catalog_id: UUID, namespace: Namespace, name: str
    ) -> StoredObject | None:
        """How the table or view is stored. None if there is none of that name."""
        ...


@dataclass(frozen=True)
class StorageKeys:
    """Temporary keys to the object storage, limited to one prefix of one bucket."""

    access_key: str
    secret_key: str = field(repr=False)
    session_token: str = field(repr=False)
    expires_at: datetime


class ObjectStorage(Protocol):
    async def create_bucket(self, name: str) -> None:
        """Create the bucket. Idempotent: an existing bucket is left as it is."""
        ...

    async def delete_bucket(self, name: str) -> None:
        """Delete the bucket and every object in it. Idempotent."""
        ...

    async def keys_for(self, bucket: str, prefix: str, lifetime: timedelta) -> StorageKeys:
        """Keys that reach only the objects under `prefix` in `bucket`, for `lifetime`.
        They cannot be revoked: they expire."""
        ...

    async def read_file(self, location: str) -> bytes:
        """The file at `location` (s3://bucket/key), whole. Raises StoredFileError."""
        ...

    async def check_files(self, locations: Sequence[str]) -> None:
        """Raises StoredFileError for the first of these files that is not there."""
        ...


class VolumeObjectNotFoundError(NotFoundError):
    """No file, or no folder, at this path of the volume."""


class VolumeUploadNotFoundError(NotFoundError):
    """The object storage has no such upload: it was completed or aborted."""


class VolumeRangeError(AppError):
    """The requested byte range starts past the end of the file."""

    status_code = 416


@dataclass(frozen=True)
class VolumeEntry:
    """A file or a folder of a volume, as listings show it: nothing specific to S3."""

    # Relative to the volume, with no leading slash; a folder's ends with "/".
    path: str
    folder: bool
    # Files only: folders have no size, time or etag of their own.
    size: int | None = None
    modified_at: datetime | None = None
    etag: str | None = None


@dataclass(frozen=True)
class VolumeListing:
    entries: Sequence[VolumeEntry]
    # Pass it back for the next page; None on the last page.
    cursor: str | None


@dataclass(frozen=True)
class VolumePart:
    """A part an upload has received."""

    number: int
    size: int


@dataclass(frozen=True)
class VolumeDownload:
    """A file, or a range of it, being read. Iterate `body` to the end, or close it."""

    body: AsyncIterator[bytes]
    # Bytes in `body`.
    length: int
    # As HTTP has it ("bytes 0-99/1234"), when only a range is read.
    content_range: str | None
    etag: str
    modified_at: datetime


class VolumeStorage(Protocol):
    """The files of volumes, in their catalog's bucket under `volumes/<volume id>/`.

    Paths are relative to the volume and already checked (volumes/paths.py): folders are
    "" (the volume itself) or end with "/".
    """

    async def list(
        self, bucket: str, volume_id: UUID, folder: str, cursor: str | None, limit: int
    ) -> VolumeListing:
        """One level of `folder`: its files and the folders directly in it, by path."""
        ...

    async def head(self, bucket: str, volume_id: UUID, path: str) -> VolumeEntry:
        """The file's details. Raises VolumeObjectNotFoundError when it is missing."""
        ...

    async def download(
        self, bucket: str, volume_id: UUID, path: str, byte_range: str | None
    ) -> VolumeDownload:
        """The file's bytes, or the range of them (as HTTP's Range header, "bytes=0-99").

        Raises VolumeObjectNotFoundError when it is missing, VolumeRangeError when the range
        starts past its end.
        """
        ...

    async def delete_file(self, bucket: str, volume_id: UUID, path: str) -> None:
        """Raises VolumeObjectNotFoundError when it is missing."""
        ...

    async def start_upload(self, bucket: str, volume_id: UUID, path: str) -> str:
        """Start an upload in parts to the file; return the storage's id for it."""
        ...

    async def send_part(
        self,
        bucket: str,
        volume_id: UUID,
        path: str,
        upload_id: str,
        number: int,
        length: int,
        body: AsyncIterator[bytes],
    ) -> None:
        """Stream part `number` (from 1) of `length` bytes, replacing one sent before.

        Raises InvalidRequestError when `body` is not `length` bytes long, and
        VolumeUploadNotFoundError when the upload is gone.
        """
        ...

    async def list_parts(
        self, bucket: str, volume_id: UUID, path: str, upload_id: str
    ) -> Sequence[VolumePart]:
        """The parts received, by number. Raises VolumeUploadNotFoundError when it is gone."""
        ...

    async def complete_upload(
        self, bucket: str, volume_id: UUID, path: str, upload_id: str
    ) -> VolumeEntry:
        """Join the parts received into the file, replacing one that is there."""
        ...

    async def abort_upload(self, bucket: str, volume_id: UUID, path: str, upload_id: str) -> None:
        """Drop the upload and its parts. Idempotent."""
        ...

    async def delete_folder(self, bucket: str, volume_id: UUID, folder: str) -> int:
        """Delete every file under `folder` ("" for the whole volume); return how many."""
        ...


class RunOutputNotFoundError(NotFoundError):
    """The run kept no output: it was not a notebook's, or it ended before keeping one."""


class RunOutputStorage(Protocol):
    """What runs keep as their output, apart from the catalogs: the executed notebook of
    a notebook's run, by its target and run."""

    async def prepare(self) -> None:
        """Make the storage ready. Idempotent."""
        ...

    async def put(self, target_id: UUID, run_id: UUID, body: bytes) -> None:
        """Keep `body` as the run's output, replacing one kept before."""
        ...

    async def get(self, target_id: UUID, run_id: UUID) -> bytes:
        """Raises RunOutputNotFoundError when the run kept none."""
        ...

    async def delete_target(self, target_id: UUID) -> None:
        """Delete the outputs of every run of the target. Idempotent."""
        ...


class QueryEngineError(UpstreamError):
    """The query engine is unreachable or failed. The message is safe to show to users."""


class QueryFailedError(InvalidRequestError):
    """The engine ran the query and rejected it: a SQL error, a missing table, a timeout.

    The message comes from the engine and is meant for whoever wrote the query.
    """


class UnreadableError(QueryFailedError):
    """The query reads something (`what`) that is not there, or that its subject may not read:
    the catalog server does not tell which."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} not found, or you have no access")
        self.what = what


class TableNotFoundError(UnreadableError):
    """A table or view."""

    def __init__(self, table: str) -> None:
        super().__init__(f"Table {table}")


class PathNotFoundError(UnreadableError):
    """A file or folder of a volume."""

    def __init__(self, path: str) -> None:
        super().__init__(f"File or folder {path}")


class UnknownCatalogError(UnreadableError):
    """A catalog where the subject has access to nothing."""

    def __init__(self, catalog: str) -> None:
        super().__init__(f"Catalog {catalog}")
        self.catalog = catalog


@dataclass(frozen=True)
class QueryCatalog:
    """A catalog the query may use, as the engine finds it on the catalog server."""

    name: str  # the catalog's name in SQL
    project_id: UUID
    catalog_id: UUID


@dataclass(frozen=True)
class ResultColumn:
    name: str
    type: str  # Spark SQL type, e.g. "bigint", "decimal(10,2)", "array<string>"


# A value as JSON holds it: decimals, dates and times as strings, binary as base64.
JsonValue = None | bool | int | float | str | list["JsonValue"] | dict[str, "JsonValue"]


@dataclass(frozen=True)
class QueryResult:
    columns: Sequence[ResultColumn]
    rows: Sequence[Sequence[JsonValue]]
    # True when the query returned more rows than were asked for; the rest are left out.
    truncated: bool


# A value for a named parameter (:name) of a query.
QueryArg = str | int | Decimal | bool | date


class QueryEngine(Protocol):
    """Runs SQL (Spark). Each run gets its own engine session, with only `catalogs` in it."""

    async def run(
        self,
        subject: ProjectSubject,
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        """Run one query and return its first `max_rows` rows. The engine signs in to the
        catalog server as `subject`, who finds there only what it may read. `args` gives the
        values of the query's named parameters: the engine binds them, they never become SQL
        text.

        Raises QueryFailedError when the engine rejects the query or it takes too long:
        an UnreadableError for what the subject does not find. Raises
        QueryEngineError when the engine cannot be reached.
        """
        ...
