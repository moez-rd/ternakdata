import uuid
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from mcp import Client
from pydantic import TypeAdapter
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.connections.schemas import ConnectionCreate
from control_plane.connections.service import ConnectionService
from control_plane.ingestions.schemas import IngestionCreate
from control_plane.ingestions.service import IngestionService
from control_plane.mcp_server.server import Services, create_mcp_server
from control_plane.projects.schemas import ProjectCreate
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.models import Run, RunStatus
from control_plane.sealing import SecretBox
from control_plane.sharing.objects.query_endpoint import EndpointCreate
from control_plane.sharing.schemas import ShareCreate
from control_plane.sharing.service import SharingService
from tests.conftest import (
    FakeCatalogServer,
    FakeObjectStorage,
    FakeQueryEngine,
    fake_probes,
    make_table,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def services(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    query_engine: FakeQueryEngine,
) -> Services:
    return Services(
        projects=ProjectService(session, catalog_server, LOCAL_PRINCIPAL),
        catalogs=CatalogService(session, catalog_server, object_storage, LOCAL_PRINCIPAL),
        queries=QueryService(session, query_engine, LOCAL_PRINCIPAL),
        ingestions=IngestionService(session, LOCAL_PRINCIPAL),
        sharing=SharingService(session, query_engine, LOCAL_PRINCIPAL, None),
    )


@pytest.fixture
async def client(services: Services) -> AsyncGenerator[Client]:
    @asynccontextmanager
    async def open_services(principal: Principal) -> AsyncGenerator[Services]:
        yield services

    # In memory there is no HTTP request to carry the caller; access is tested in test_access.
    server = create_mcp_server(open_services, caller=lambda ctx: LOCAL_PRINCIPAL)
    async with Client(server) as client:
        yield client


@pytest.fixture(autouse=True)
async def sales(services: Services, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalog prod, holding bronze.orders and an empty silver.daily."""
    await services.projects.create(ProjectCreate(slug="sales", display_name="Sales"))
    catalog = await services.catalogs.create(
        "sales", CatalogCreate(slug="prod", display_name="Production")
    )
    catalog_server.add_table(catalog.id, make_table(("bronze",), "orders"))
    catalog_server.add_namespace(catalog.id, ("silver", "daily"))


async def call(client: Client, tool: str, **arguments: Any) -> Any:
    """The tool's structured result. Lists come wrapped as {"result": [...]}."""
    result = await client.call_tool(tool, arguments)
    assert not result.is_error, result.content
    assert result.structured_content is not None
    return result.structured_content.get("result", result.structured_content)


async def test_only_run_ingestion_changes_anything(client: Client) -> None:
    tools = (await client.list_tools()).tools

    assert {tool.name for tool in tools} == {
        "list_projects",
        "list_catalogs",
        "list_namespaces",
        "list_tables",
        "describe_table",
        "run_query",
        "list_shared_with_me",
        "list_shares",
        "call_endpoint",
        "list_ingestions",
        "run_ingestion",
        "list_runs",
    }
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is (tool.name != "run_ingestion")
        assert tool.annotations.destructive_hint is not True


async def test_list_projects(client: Client) -> None:
    projects = await call(client, "list_projects")

    assert {"slug": "sales", "display_name": "Sales", "status": "active"} in projects


async def test_list_catalogs(client: Client) -> None:
    catalogs = await call(client, "list_catalogs", project="sales")

    assert [(c["slug"], c["status"]) for c in catalogs] == [("prod", "active")]


async def test_list_namespaces(client: Client) -> None:
    assert await call(client, "list_namespaces", project="sales", catalog="prod") == [
        ["bronze"],
        ["silver"],
    ]
    nested = await call(
        client, "list_namespaces", project="sales", catalog="prod", parent=["silver"]
    )
    assert nested == [["silver", "daily"]]


async def test_list_tables(client: Client) -> None:
    tables = await call(
        client, "list_tables", project="sales", catalog="prod", namespace=["bronze"]
    )

    assert tables == ["orders"]


async def test_describe_table(client: Client) -> None:
    table = await call(
        client,
        "describe_table",
        project="sales",
        catalog="prod",
        namespace=["bronze"],
        table="orders",
    )

    assert table["sql_name"] == "prod.bronze.orders"
    assert table["columns"][1] == {
        "name": "amount",
        "type": "decimal(10, 2)",
        "required": False,
        "doc": "In rupiah",
    }
    assert table["partitioning"] == ["day(created_at)"]
    assert table["current_snapshot"]["total_records"] == 1200


async def test_run_query(client: Client, query_engine: FakeQueryEngine) -> None:
    result = await call(
        client, "run_query", project="sales", sql="SELECT * FROM prod.bronze.orders"
    )

    assert result == {
        "columns": [{"name": "one", "type": "int"}],
        "rows": [[1]],
        "truncated": False,
    }
    ((catalogs, _, max_rows),) = query_engine.runs
    assert ([c.name for c in catalogs], max_rows) == (["prod"], 100)


@pytest.fixture
async def orders(services: Services) -> None:
    """Share partners, with endpoint orders: a customer's orders since a day, by default
    2026-01-01."""
    await services.sharing.create_share(
        "sales", ShareCreate(slug="partners", display_name="Partners")
    )
    await services.sharing.create_endpoint(
        "sales",
        "partners",
        EndpointCreate.model_validate(
            {
                "slug": "orders",
                "display_name": "Orders",
                "description": "A customer's orders",
                "sql": "SELECT * FROM prod.bronze.orders WHERE customer_id = :customer "
                "AND day >= :since AND paid = :paid AND total >= :min_total",
                "parameters": [
                    {"name": "customer", "type": "integer"},
                    {"name": "since", "type": "date", "default": "2026-01-01"},
                    {"name": "paid", "type": "boolean", "default": "true"},
                    {"name": "min_total", "type": "number", "default": "0"},
                ],
                "max_rows": 50,
            }
        ),
    )


@pytest.mark.usefixtures("orders")
async def test_list_shares(client: Client) -> None:
    (share,) = await call(client, "list_shares", project="sales")
    (endpoint,) = share["endpoints"]

    assert (share["project"], share["slug"]) == ("sales", "partners")
    assert (endpoint["slug"], endpoint["max_rows"]) == ("orders", 50)
    assert endpoint["parameters"][0] == {
        "name": "customer",
        "type": "integer",
        "default": None,
        "description": "",
    }
    # Only what it takes, not its query.
    assert "sql" not in endpoint


@pytest.mark.usefixtures("orders")
async def test_nothing_is_shared_with_the_local_user(client: Client) -> None:
    assert await call(client, "list_shared_with_me") == []


@pytest.mark.usefixtures("orders")
async def test_call_endpoint(client: Client, query_engine: FakeQueryEngine) -> None:
    result = await call(
        client,
        "call_endpoint",
        project="sales",
        share="partners",
        endpoint="orders",
        parameters={"customer": 7, "paid": False, "min_total": 12.5},
        max_rows=10,
    )

    assert result["rows"] == [[1]]
    ((_, _, max_rows),) = query_engine.runs
    assert max_rows == 10
    # JSON values become the parameters' types; defaults fill in the rest.
    assert query_engine.args == [
        {"customer": 7, "since": date(2026, 1, 1), "paid": False, "min_total": Decimal("12.5")}
    ]


@pytest.mark.usefixtures("orders")
async def test_call_endpoint_never_returns_more_than_its_max(
    client: Client, query_engine: FakeQueryEngine
) -> None:
    await call(
        client,
        "call_endpoint",
        project="sales",
        share="partners",
        endpoint="orders",
        parameters={"customer": "7"},
        max_rows=1000,
    )

    assert query_engine.runs[0][2] == 50


@pytest.fixture
async def shop(services: Services, session: AsyncSession, secret_box: SecretBox) -> None:
    """Ingestion shop: shop's public.orders into prod.shop_raw."""
    connections = ConnectionService(session, fake_probes(), secret_box, LOCAL_PRINCIPAL)
    await connections.create(
        "sales",
        TypeAdapter(ConnectionCreate).validate_python(
            {
                "slug": "shop",
                "kind": "postgres",
                "display_name": "Shop",
                "settings": {"host": "db", "database": "shop", "user": "reader"},
                "secret": "s3cret",
            }
        ),
    )
    await services.ingestions.create(
        "sales",
        IngestionCreate.model_validate(
            {
                "slug": "shop",
                "display_name": "Shop",
                "connection": "shop",
                "catalog": "prod",
                "namespace": "shop_raw",
                "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
            }
        ),
    )


@pytest.mark.usefixtures("shop")
async def test_list_ingestions(client: Client) -> None:
    assert await call(client, "list_ingestions", project="sales") == [
        {
            "slug": "shop",
            "display_name": "Shop",
            "connection": "shop",
            "source": {
                "kind": "postgres",
                "db_schema": "public",
                "tables": [
                    {"name": "orders", "mode": "replace", "primary_key": [], "cursor": None}
                ],
            },
            "target": "prod.shop_raw",
        }
    ]


@pytest.mark.usefixtures("shop")
async def test_run_ingestion_and_follow_it(client: Client, session: AsyncSession) -> None:
    started = await call(client, "run_ingestion", project="sales", ingestion="shop")
    # What the orchestrator does with it.
    await session.execute(
        update(Run)
        .where(Run.id == uuid.UUID(started["id"]))
        .values(
            status=RunStatus.SUCCEEDED,
            result={"tables": [{"name": "orders", "rows": 3}]},
            started_at=func.now(),
            finished_at=func.now(),
        )
    )
    await session.commit()
    (latest,) = await call(client, "list_runs", project="sales", ingestion="shop")

    assert started["status"] == "queued"
    assert (latest["id"], latest["status"]) == (started["id"], "succeeded")
    assert latest["tables"] == [{"name": "orders", "rows": 3}]


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("list_catalogs", {"project": "missing"}, "Project 'missing' not found"),
        (
            "list_tables",
            {"project": "sales", "catalog": "prod", "namespace": ["gold"]},
            "Namespace gold does not exist",
        ),
        (
            "describe_table",
            {"project": "sales", "catalog": "prod", "namespace": ["bronze"], "table": "nope"},
            "Table nope does not exist",
        ),
        (
            "run_query",
            {"project": "sales", "sql": "DROP TABLE prod.bronze.orders"},
            "Only queries that read data can run here",
        ),
        (
            "run_ingestion",
            {"project": "sales", "ingestion": "nope"},
            "Ingestion 'nope' not found",
        ),
        (
            "call_endpoint",
            {"project": "sales", "share": "partners", "endpoint": "orders"},
            "Give a value for the parameter customer",
        ),
        (
            "call_endpoint",
            {
                "project": "sales",
                "share": "partners",
                "endpoint": "orders",
                "parameters": {"customer": 1.5},
            },
            "The parameter customer: expected a whole number",
        ),
        (
            "call_endpoint",
            {
                "project": "sales",
                "share": "partners",
                "endpoint": "orders",
                "parameters": {"region": "eu"},
            },
            "no parameter region",
        ),
        (
            "call_endpoint",
            {"project": "sales", "share": "partners", "endpoint": "nope"},
            "Endpoint 'nope' not found",
        ),
    ],
)
@pytest.mark.usefixtures("orders")
async def test_errors_reach_the_agent(
    client: Client, tool: str, arguments: dict[str, Any], message: str
) -> None:
    result = await client.call_tool(tool, arguments)

    assert result.is_error
    assert message in str(result.content)


async def test_empty_namespace_is_rejected(client: Client) -> None:
    result = await client.call_tool(
        "list_tables", {"project": "sales", "catalog": "prod", "namespace": []}
    )

    assert result.is_error
