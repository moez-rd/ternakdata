from collections.abc import AsyncGenerator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.db import get_session
from control_plane.deps import get_catalog_server, get_object_storage
from control_plane.main import create_app
from control_plane.ports import (
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    Column,
    Namespace,
    ObjectStorageError,
    Snapshot,
    Table,
)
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
        return sorted(
            ns for ns in contents if len(ns) == len(parent) + 1 and ns[: len(parent)] == parent
        )

    async def list_tables(self, catalog_id: UUID, namespace: Namespace) -> list[str]:
        return sorted(self._namespace(catalog_id, namespace))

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
    authenticator: Authenticator,
) -> FastAPI:
    app = create_app(authenticator)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_catalog_server] = lambda: catalog_server
    app.dependency_overrides[get_object_storage] = lambda: object_storage
    # The MCP server opens its own database sessions: the test's one, kept open.
    app.state.open_db = lambda: nullcontext(session)
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
