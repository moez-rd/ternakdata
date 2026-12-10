"""Output ports: the outside systems the services drive, described from their side.

Adapters: lakekeeper/client.py implements CatalogServer, s3/client.py ObjectStorage,
spark/engine.py QueryEngine, sources/postgres.py SourceDatabase and sources/rest_api.py
SourceApi. deps.py picks the adapters; tests use in-memory fakes.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError, UpstreamError
from control_plane.sources.types import RestAuth, RestResource


class CatalogServerError(UpstreamError):
    """The catalog server could not complete a request. The message is safe to show to users."""


class CatalogNotEmptyError(ConflictError):
    """The catalog still holds namespaces or tables, so it cannot be deleted."""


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


class ObjectStorageError(UpstreamError):
    """The object storage could not complete a request. The message is safe to show to users."""


class CatalogServer(Protocol):
    """The service that hosts our catalogs (Lakekeeper). Each project has its own project there."""

    async def create_project(self, project_id: UUID, name: str) -> str:
        """Create the catalog server project for `project_id` and return its id there.

        Idempotent: if a previous attempt already created it, return the existing id.
        """
        ...

    async def delete_project(self, project_id: UUID) -> None:
        """Delete the catalog server project for `project_id`, if there is one.

        Idempotent: a missing project is not an error. Keyed by our project id, not the
        catalog server's id, so a project whose creation timed out can still be cleaned up.
        """
        ...

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        """Create catalog `catalog_id` in the project, storing its data in `bucket`.

        `name` is the name engines use for the catalog. Idempotent: an existing
        catalog with this id is left as it is.
        """
        ...

    async def delete_catalog(self, catalog_id: UUID) -> None:
        """Delete the catalog, if there is one. Its data in the bucket is not touched.

        Idempotent. Raises CatalogNotEmptyError while it still holds namespaces or tables.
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


class ObjectStorage(Protocol):
    async def create_bucket(self, name: str) -> None:
        """Create the bucket. Idempotent: an existing bucket is left as it is."""
        ...

    async def delete_bucket(self, name: str) -> None:
        """Delete the bucket and every object in it. Idempotent."""
        ...


class QueryEngineError(UpstreamError):
    """The query engine is unreachable or failed. The message is safe to show to users."""


class QueryFailedError(InvalidRequestError):
    """The engine ran the query and rejected it: a SQL error, a missing table, a timeout.

    The message comes from the engine and is meant for whoever wrote the query.
    """


@dataclass(frozen=True)
class QueryCatalog:
    """A catalog the query may use, as the engine finds it on the catalog server."""

    name: str  # the catalog name in SQL: its slug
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
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        """Run one query and return its first `max_rows` rows. `args` gives the values of
        its named parameters: the engine binds them, they never become SQL text.

        Raises QueryFailedError when the engine rejects the query or it takes too long,
        and QueryEngineError when the engine cannot be reached.
        """
        ...


class SourceError(UpstreamError):
    """A source database could not be reached or refused us. The message is safe to show."""


@dataclass(frozen=True)
class PostgresLogin:
    """How to connect to a user's PostgreSQL database."""

    host: str
    port: int
    database: str
    user: str
    password: str = field(repr=False)
    sslmode: str


@dataclass(frozen=True)
class SourceColumn:
    name: str
    type: str  # as the source database writes it, e.g. "numeric(12,2)"
    nullable: bool


@dataclass(frozen=True)
class SourceTable:
    name: str
    columns: Sequence[SourceColumn]
    primary_key: Sequence[str]  # column names, in key order; empty without a primary key


class SourceDatabase(Protocol):
    """Databases users connect to as a source of data (PostgreSQL)."""

    async def check(self, login: PostgresLogin) -> None:
        """Connects and disconnects. Raises SourceError when that fails."""
        ...

    async def list_tables(self, login: PostgresLogin, schema: str) -> list[SourceTable]:
        """The tables in `schema` the login may read, by name. Raises SourceError."""
        ...


@dataclass(frozen=True)
class RestApiLogin:
    """How to call a user's REST API: RestApiSettings, with the secret."""

    base_url: str
    auth: RestAuth
    headers: Mapping[str, str]
    check_path: str | None
    secret: str | None = field(repr=False)


# How to reach a connection's source, as its kind says. Match on it with assert_never, so
# a new kind is a type error wherever it is not handled yet.
Login = PostgresLogin | RestApiLogin


@dataclass(frozen=True)
class Sample:
    """The first page of a REST resource."""

    url: str  # without the secret
    data_selector: str | None  # where the rows were found; None: the body itself
    rows: Sequence[Mapping[str, Any]]  # the first few
    row_count: int  # on the page


class SourceApi(Protocol):
    """REST APIs users connect to as a source of data. Calls only public addresses, unless
    the deployment allows private ones (ALLOW_PRIVATE_SOURCES)."""

    async def check(self, login: RestApiLogin) -> None:
        """Signs in, and calls the check path when there is one. Raises SourceError."""
        ...

    async def sample(
        self, login: RestApiLogin, resource: RestResource, parent: RestResource | None
    ) -> Sample:
        """The first page of `resource`; for a child resource, of the first row of `parent`.
        Raises SourceError."""
        ...
