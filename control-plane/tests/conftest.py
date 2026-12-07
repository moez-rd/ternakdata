import asyncio
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.db import get_session
from control_plane.deps import (
    get_catalog_server,
    get_object_storage,
    get_secret_box,
    get_source_database,
)
from control_plane.main import create_app
from control_plane.ports import (
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    Column,
    Namespace,
    NodeResult,
    ObjectStorageError,
    PostgresLogin,
    QueryCatalog,
    QueryResult,
    ResultColumn,
    RunOutcome,
    Snapshot,
    SourceColumn,
    SourceError,
    SourceTable,
    Table,
    TableRows,
)
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.launcher import RunLauncher
from control_plane.sealing import SecretBox
from control_plane.settings import get_settings


def make_table(namespace: Namespace = ("bronze",), name: str = "orders") -> Table:
    """A small partitioned table with one snapshot."""
    return Table(
        namespace=namespace,
        name=name,
        location=f"s3://bucket/{'/'.join(namespace)}/{name}",
        format_version=2,
        columns=[
            Column(name="id", type="long", required=True, doc=None),
            Column(name="amount", type="decimal(10, 2)", required=False, doc="In rupiah"),
            Column(name="created_at", type="timestamptz", required=True, doc=None),
        ],
        partitioning=["day(created_at)"],
        current_snapshot=Snapshot(
            id=42,
            committed_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
            operation="append",
            total_records=1200,
        ),
        snapshot_count=3,
        properties={"write.format.default": "parquet"},
    )


class FakeCatalogServer:
    """In-memory CatalogServer. Set `fail = True` to simulate an unreachable catalog server."""

    def __init__(self) -> None:
        self.projects: dict[UUID, str] = {}
        self.catalogs: dict[UUID, str] = {}  # catalog id → bucket
        self.non_empty: set[UUID] = set()  # catalogs that still hold namespaces
        # catalog id → namespace → table name → table. Fill with add_namespace/add_table.
        self.contents: dict[UUID, dict[Namespace, dict[str, Table]]] = {}
        self.fail = False

    async def create_project(self, project_id: UUID, name: str) -> str:
        self._check()
        self.projects[project_id] = name
        return str(project_id)

    async def delete_project(self, project_id: UUID) -> None:
        self._check()
        self.projects.pop(project_id, None)

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        self._check()
        self.catalogs[catalog_id] = bucket

    async def delete_catalog(self, catalog_id: UUID) -> None:
        self._check()
        if catalog_id in self.non_empty:
            raise CatalogNotEmptyError("The catalog still holds namespaces or tables.")
        self.catalogs.pop(catalog_id, None)

    def add_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        """Adds the namespace and each of its parents, as creating it in Spark would need."""
        contents = self.contents.setdefault(catalog_id, {})
        for depth in range(1, len(namespace) + 1):
            contents.setdefault(namespace[:depth], {})

    def add_table(self, catalog_id: UUID, table: Table) -> None:
        self.add_namespace(catalog_id, table.namespace)
        self.contents[catalog_id][table.namespace][table.name] = table

    async def list_namespaces(self, catalog_id: UUID, parent: Namespace = ()) -> list[Namespace]:
        self._check()
        contents = self.contents.get(catalog_id, {})
        if parent and parent not in contents:
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(parent)} does not exist")
        # Reversed: the catalog server promises no order, so the service has to sort.
        return sorted(
            (ns for ns in contents if len(ns) == len(parent) + 1 and ns[: len(parent)] == parent),
            reverse=True,
        )

    async def list_tables(self, catalog_id: UUID, namespace: Namespace) -> list[str]:
        return sorted(self._namespace(catalog_id, namespace), reverse=True)

    async def load_table(self, catalog_id: UUID, namespace: Namespace, name: str) -> Table:
        tables = self._namespace(catalog_id, namespace)
        if name not in tables:
            raise CatalogObjectNotFoundError(f"Table {name} does not exist")
        return tables[name]

    def _namespace(self, catalog_id: UUID, namespace: Namespace) -> dict[str, Table]:
        self._check()
        tables = self.contents.get(catalog_id, {}).get(namespace)
        if tables is None:
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(namespace)} does not exist")
        return tables

    def _check(self) -> None:
        if self.fail:
            raise CatalogServerError("Catalog server is unreachable")


class FakeObjectStorage:
    """In-memory ObjectStorage. Set `fail = True` to simulate unreachable storage."""

    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.fail = False

    async def create_bucket(self, name: str) -> None:
        self._check()
        self.buckets.add(name)

    async def delete_bucket(self, name: str) -> None:
        self._check()
        self.buckets.discard(name)

    def _check(self) -> None:
        if self.fail:
            raise ObjectStorageError("Object storage is unreachable")


class FakeQueryEngine:
    """QueryEngine that keeps every run it gets and answers with `result`.

    Set `error` to an exception to make runs fail with it.
    """

    def __init__(self) -> None:
        self.runs: list[tuple[list[QueryCatalog], str, int]] = []
        self.result = QueryResult(columns=[ResultColumn("one", "int")], rows=[[1]], truncated=False)
        self.error: Exception | None = None

    async def run(self, catalogs: Sequence[QueryCatalog], sql: str, max_rows: int) -> QueryResult:
        self.runs.append((list(catalogs), sql, max_rows))
        if self.error is not None:
            raise self.error
        return self.result


class FakeSourceDatabase:
    """SourceDatabase that keeps every login it gets and answers with `tables`.

    Set `error` to a message to make it fail as an unreachable database would.
    """

    def __init__(self) -> None:
        self.logins: list[PostgresLogin] = []
        self.tables = [
            SourceTable(
                name="orders",
                columns=[
                    SourceColumn("id", "bigint", nullable=False),
                    SourceColumn("total", "numeric(12,2)", nullable=True),
                ],
                primary_key=["id"],
            )
        ]
        self.error: str | None = None

    async def check(self, login: PostgresLogin) -> None:
        self._connect(login)

    async def list_tables(self, login: PostgresLogin, schema: str) -> list[SourceTable]:
        self._connect(login)
        return self.tables if schema == "public" else []

    def _connect(self, login: PostgresLogin) -> None:
        self.logins.append(login)
        if self.error is not None:
            raise SourceError(self.error)


class FakeJobRunner:
    """JobRunner that keeps every spec it gets and answers with `outcome`.

    Set `gate` to an unset asyncio.Event to hold runs as running until it is set;
    `started` is set once a run has reached the runner.
    """

    def __init__(self, outcome: RunOutcome) -> None:
        self.specs: list[dict[str, Any]] = []
        self.outcome = outcome
        self.gate: asyncio.Event | None = None
        self.started = asyncio.Event()

    async def run(self, spec: Mapping[str, Any]) -> RunOutcome:
        self.specs.append(dict(spec))
        self.started.set()
        if self.gate is not None:
            await self.gate.wait()
        return self.outcome


RUN_ENVIRONMENT = RunEnvironment(
    catalog_uri="http://lakekeeper.test/catalog",
    storage_endpoint="http://s3.test:9000",
    storage_region="us-east-1",
    storage_access_key="storage-user",
    storage_secret_key="storage-secret",
    spark_remote="sc://spark.test:15002",
    spark_catalog_uri="http://lakekeeper.internal.test/catalog",
)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def catalog_server() -> FakeCatalogServer:
    return FakeCatalogServer()


@pytest.fixture
def object_storage() -> FakeObjectStorage:
    return FakeObjectStorage()


@pytest.fixture
def query_engine() -> FakeQueryEngine:
    return FakeQueryEngine()


@pytest.fixture
def source_database() -> FakeSourceDatabase:
    return FakeSourceDatabase()


@pytest.fixture
def secret_box() -> SecretBox:
    return SecretBox("a-test-key-that-is-long-enough-to-use")


@pytest.fixture
def ingest_runner() -> FakeJobRunner:
    return FakeJobRunner(RunOutcome(status="succeeded", tables=[TableRows("orders", 3)]))


@pytest.fixture
def dbt_runner() -> FakeJobRunner:
    return FakeJobRunner(
        RunOutcome(
            status="succeeded",
            commit="83050db07eba66455c25662857e895b3fa41a4fc",
            nodes=[
                NodeResult(
                    name="fct_sales",
                    kind="model",
                    status="success",
                    seconds=0.5,
                    relation="lab.shop_mart.fct_sales",
                ),
                NodeResult(name="unique_fct_sales_id", kind="test", status="success", seconds=0.2),
            ],
        )
    )


@pytest.fixture
async def session() -> AsyncGenerator[AsyncSession]:
    """A session on the real database whose changes are rolled back after each test.

    Everything runs inside one outer transaction. join_transaction_mode turns the
    service's commit()/rollback() into savepoints, so the code under test behaves as
    usual while nothing is left behind. Needs the migration applied (control-plane:migrate).
    """
    # NullPool: no connection outlives the test's event loop.
    engine = create_async_engine(get_settings().database_url, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


@pytest.fixture
def run_launcher(
    session: AsyncSession,
    ingest_runner: FakeJobRunner,
    dbt_runner: FakeJobRunner,
    secret_box: SecretBox,
) -> RunLauncher:
    """Carries out runs on the test's session. Await `wait()` before checking a run."""
    return RunLauncher(
        lambda: nullcontext(session),
        ingest_runner=ingest_runner,
        dbt_runner=dbt_runner,
        secret_box=secret_box,
        environment=RUN_ENVIRONMENT,
    )


@pytest.fixture
def principal() -> Principal:
    """Who the services act for in service tests: the local user, who may do everything."""
    return LOCAL_PRINCIPAL


@pytest.fixture
def authenticator() -> Authenticator:
    """Authentication off. Tests of login override this with one using a fake IdP."""
    return Authenticator(None, timedelta(hours=1))


@pytest.fixture
def app(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    query_engine: FakeQueryEngine,
    source_database: FakeSourceDatabase,
    secret_box: SecretBox,
    run_launcher: RunLauncher,
    authenticator: Authenticator,
) -> FastAPI:
    app = create_app(authenticator)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_catalog_server] = lambda: catalog_server
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    app.dependency_overrides[get_source_database] = lambda: source_database
    app.dependency_overrides[get_secret_box] = lambda: secret_box
    # Read from app.state, as the MCP server does too; set there by the lifespan.
    app.state.query_engine = query_engine
    app.state.run_launcher = run_launcher
    # The MCP server opens its own database sessions: the test's one, kept open.
    app.state.open_db = lambda: nullcontext(session)
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
