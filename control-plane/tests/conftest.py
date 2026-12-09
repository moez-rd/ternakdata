import asyncio
from collections.abc import AsyncGenerator, Generator, Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from pydantic import SecretStr
from sqlalchemy import func, text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.db import Base, get_session
from control_plane.deps import (
    get_catalog_server,
    get_object_storage,
    get_secret_box,
    get_source_api,
    get_source_database,
)
from control_plane.main import create_app
from control_plane.ports import (
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    Column,
    Namespace,
    ObjectStorageError,
    PostgresLogin,
    QueryArg,
    QueryCatalog,
    QueryResult,
    RestApiLogin,
    ResultColumn,
    Sample,
    Snapshot,
    SourceColumn,
    SourceError,
    SourceTable,
    Table,
)
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import Run, RunLog, RunStatus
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
        # The arguments of each run, in the same order.
        self.args: list[dict[str, QueryArg]] = []
        self.result = QueryResult(columns=[ResultColumn("one", "int")], rows=[[1]], truncated=False)
        self.error: Exception | None = None

    async def run(
        self,
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        self.runs.append((list(catalogs), sql, max_rows))
        self.args.append(dict(args or {}))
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


class FakeSourceApi:
    """SourceApi that keeps every login it gets, and answers a sample with `rows`.

    Set `error` to a message to make it fail as an unreachable API would.
    """

    def __init__(self) -> None:
        self.logins: list[RestApiLogin] = []
        self.rows: list[dict[str, Any]] = [{"id": 1, "total": 9.5}]
        self.error: str | None = None

    async def check(self, login: RestApiLogin) -> None:
        self._call(login)

    async def sample(self, login: RestApiLogin, resource: Any, parent: Any) -> Sample:
        self._call(login)
        return Sample(
            url=f"{login.base_url}/{resource.path}",
            data_selector=resource.data_selector,
            rows=self.rows,
            row_count=len(self.rows),
        )

    def _call(self, login: RestApiLogin) -> None:
        self.logins.append(login)
        if self.error is not None:
            raise SourceError(self.error)


INTERNAL_TOKEN = "test-internal-token"


class FakeOrchestrator:
    """Does what the orchestrator does to runs, on the test's session and through the
    internal API: claims them, asks for their spec, writes logs and finishes them."""

    def __init__(self, session: AsyncSession, client: httpx.AsyncClient) -> None:
        self.session = session
        self.client = client

    async def claim(self, run_id: str | UUID) -> None:
        await self._update(
            run_id,
            status=RunStatus.RUNNING,
            worker_id="test-worker",
            started_at=func.now(),
            lease_expires_at=func.now() + timedelta(minutes=1),
        )

    async def spec(self, run_id: str | UUID, token: str | None = INTERNAL_TOKEN) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        return await self.client.post(f"/internal/v1/runs/{run_id}/spec", headers=headers)

    async def claimed_spec(self, run_id: str | UUID) -> dict[str, Any]:
        """Claims the run and returns its spec, which must be there."""
        await self.claim(run_id)
        response = await self.spec(run_id)
        assert response.status_code == 200, response.text
        return response.json()

    async def log(self, run_id: str | UUID, *chunks: str) -> None:
        for seq, chunk in enumerate(chunks, start=1):
            self.session.add(RunLog(run_id=UUID(str(run_id)), seq=seq, text=chunk))
        await self.session.commit()

    async def finish(self, run_id: str | UUID, status: RunStatus, **fields: Any) -> None:
        await self._update(run_id, status=status, finished_at=func.now(), **fields)

    async def _update(self, run_id: str | UUID, **values: Any) -> None:
        await self.session.execute(update(Run).where(Run.id == UUID(str(run_id))).values(**values))
        await self.session.commit()


RUN_ENVIRONMENT = RunEnvironment(
    catalog_uri="http://lakekeeper.test/catalog",
    storage_endpoint="http://s3.test:9000",
    storage_region="us-east-1",
    storage_access_key="storage-user",
    storage_secret_key="storage-secret",
    spark_remote="sc://spark.test:15002",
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
def source_api() -> FakeSourceApi:
    return FakeSourceApi()


@pytest.fixture
def secret_box() -> SecretBox:
    return SecretBox("a-test-key-that-is-long-enough-to-use")


TEST_SCHEMA = "pytest"


@pytest.fixture(scope="session")
def test_database() -> Generator[str]:
    """An isolated PostgreSQL schema created fresh for the test run and dropped after.

    Keeps tests independent of whatever data exists in the developer's `public` schema,
    without needing superuser privileges to create a separate database.
    """
    url = get_settings().database_url

    async def setup() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
            await connection.execute(text(f"CREATE SCHEMA {TEST_SCHEMA}"))
            await connection.execute(text(f"SET search_path TO {TEST_SCHEMA}"))
            await connection.run_sync(Base.metadata.create_all)
        await engine.dispose()

    async def teardown() -> None:
        engine = create_async_engine(url, poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {TEST_SCHEMA} CASCADE"))
        await engine.dispose()

    asyncio.run(setup())
    try:
        yield url
    finally:
        asyncio.run(teardown())


@pytest.fixture
async def session(test_database: str) -> AsyncGenerator[AsyncSession]:
    """A session on the isolated test schema whose changes are rolled back after each test.

    Everything runs inside one outer transaction. join_transaction_mode turns the
    service's commit()/rollback() into savepoints, so the code under test behaves as
    usual while nothing is left behind.
    """
    # NullPool: no connection outlives the test's event loop.
    engine = create_async_engine(
        test_database,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": TEST_SCHEMA}},
    )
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
    source_api: FakeSourceApi,
    secret_box: SecretBox,
    authenticator: Authenticator,
    monkeypatch: pytest.MonkeyPatch,
) -> FastAPI:
    app = create_app(authenticator)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_catalog_server] = lambda: catalog_server
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    app.dependency_overrides[get_source_database] = lambda: source_database
    app.dependency_overrides[get_source_api] = lambda: source_api
    app.dependency_overrides[get_secret_box] = lambda: secret_box
    # Read from app.state, as the MCP server does too; set there by the lifespan.
    app.state.query_engine = query_engine
    app.state.run_environment = RUN_ENVIRONMENT
    monkeypatch.setattr(get_settings(), "internal_token", SecretStr(INTERNAL_TOKEN))
    # As in production, whatever the developer's .env says.
    monkeypatch.setattr(get_settings(), "allow_local_repositories", False)
    # The MCP server opens its own database sessions: the test's one, kept open.
    app.state.open_db = lambda: nullcontext(session)
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


@pytest.fixture
def orchestrator(session: AsyncSession, client: httpx.AsyncClient) -> FakeOrchestrator:
    return FakeOrchestrator(session, client)
