import uuid
from collections.abc import AsyncGenerator
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from mcp import Client
from pydantic import TypeAdapter
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.connections.schemas import ConnectionCreate
from control_plane.grants.schemas import GrantGive
from control_plane.ingestions.schemas import IngestionCreate
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.mcp_server.server import Services, create_mcp_server
from control_plane.projects.schemas import ProjectCreate
from control_plane.runs.models import Run, RunStatus
from control_plane.runtime import Runtime
from control_plane.service_accounts.schemas import ServiceAccountCreate
from control_plane.sharing.objects.query_endpoint import EndpointCreate
from control_plane.sharing.schemas import CollectionCreate
from tests.conftest import (
    FakeCatalogServer,
    FakeQueryEngine,
    make_table,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def services(session: AsyncSession, runtime: Runtime) -> Services:
    return runtime.mcp_services(session, LOCAL_PRINCIPAL)


@pytest.fixture
async def client(runtime: Runtime) -> AsyncGenerator[Client]:
    # In memory there is no HTTP request to carry the caller; access is tested in test_access.
    server = create_mcp_server(runtime.open_mcp_services, caller=lambda ctx: LOCAL_PRINCIPAL)
    async with Client(server) as client:
        yield client


@pytest.fixture(autouse=True)
async def sales(services: Services, catalog_server: FakeCatalogServer) -> str:
    """Project Sales with catalog prod, holding bronze.orders and an empty silver.daily: its
    id."""
    project = await services.projects.create(ProjectCreate(display_name="Sales"))
    catalog = await services.catalogs.create(
        project.short_id, CatalogCreate(sql_name="prod", display_name="Production")
    )
    catalog_server.add_table(catalog.id, make_table(("bronze",), "orders"))
    catalog_server.add_namespace(catalog.id, ("silver", "daily"))
    return project.short_id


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
        "list_endpoints",
        "list_collections",
        "call_endpoint",
        "list_ingestions",
        "run_ingestion",
        "list_runs",
    }
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is (tool.name != "run_ingestion")
        assert tool.annotations.destructive_hint is not True


async def test_list_projects(sales: str, client: Client) -> None:
    projects = await call(client, "list_projects")

    assert {"id": sales, "display_name": "Sales", "status": "active"} in projects


async def test_list_catalogs(sales: str, client: Client) -> None:
    catalogs = await call(client, "list_catalogs", project=sales)

    assert [(c["sql_name"], c["status"]) for c in catalogs] == [("prod", "active")]


async def test_list_namespaces(sales: str, client: Client) -> None:
    assert await call(client, "list_namespaces", project=sales, catalog="prod") == [
        ["bronze"],
        ["silver"],
    ]
    nested = await call(client, "list_namespaces", project=sales, catalog="prod", parent=["silver"])
    assert nested == [["silver", "daily"]]


async def test_list_tables(sales: str, client: Client) -> None:
    tables = await call(client, "list_tables", project=sales, catalog="prod", namespace=["bronze"])

    assert tables == ["orders"]


async def test_describe_table(sales: str, client: Client) -> None:
    table = await call(
        client,
        "describe_table",
        project=sales,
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


async def test_run_query(sales: str, client: Client, query_engine: FakeQueryEngine) -> None:
    result = await call(client, "run_query", project=sales, sql="SELECT * FROM prod.bronze.orders")

    assert result == {
        "columns": [{"name": "one", "type": "int"}],
        "rows": [[1]],
        "truncated": False,
    }
    ((catalogs, _, max_rows),) = query_engine.runs
    assert ([c.name for c in catalogs], max_rows) == (["prod"], 100)
    # As the caller, who here is the local user.
    assert query_engine.subjects == [
        ProjectSubject(catalogs[0].project_id, LOCAL_PRINCIPAL.user_id, Access.READ)
    ]


@pytest.fixture
async def orders(
    services: Services, sales: str, runtime: Runtime, session: AsyncSession
) -> tuple[str, str]:
    """Collection Partners, with endpoint Orders: a customer's orders since a day, by default
    2026-01-01. The ids of both."""
    collection = await services.sharing.create_collection(
        sales, CollectionCreate(display_name="Partners")
    )
    account = await runtime.service_accounts(session, LOCAL_PRINCIPAL).create(
        sales, ServiceAccountCreate(name="reader")
    )
    await runtime.grants(session, LOCAL_PRINCIPAL).give(
        sales,
        GrantGive.model_validate(
            {
                "receiver": {"kind": "service_account", "id": account.short_id},
                "object": {"catalog": "prod"},
                "access": "read",
            }
        ),
    )
    endpoint = await services.sharing.create_endpoint(
        sales,
        EndpointCreate.model_validate(
            {
                "display_name": "Orders",
                "description": "A customer's orders",
                "run_as_id": account.short_id,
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
    await services.sharing.add_to_collection(sales, collection.short_id, endpoint.id)
    return collection.short_id, endpoint.id


async def test_list_endpoints_and_collections(
    orders: tuple[str, str], sales: str, client: Client
) -> None:
    (collection,) = await call(client, "list_collections", project=sales)
    (endpoint,) = collection["endpoints"]

    assert collection["project"] == {"id": sales, "display_name": "Sales"}
    assert (collection["id"], collection["display_name"]) == (orders[0], "Partners")
    assert (endpoint["id"], endpoint["max_rows"]) == (orders[1], 50)
    assert endpoint["parameters"][0] == {
        "name": "customer",
        "type": "integer",
        "default": None,
        "description": "",
    }
    # Only what it takes, not its query.
    assert "sql" not in endpoint
    assert await call(client, "list_endpoints", project=sales) == [
        endpoint | {"missing_grants": []}
    ]
    # Consumers get collections in the same shape: they are not told what an endpoint lacks.
    assert "missing_grants" not in endpoint


async def test_list_endpoints_names_missing_grants(
    sales: str, services: Services, session: AsyncSession, runtime: Runtime, client: Client
) -> None:
    accounts = runtime.service_accounts(session, LOCAL_PRINCIPAL)
    account = await accounts.create(sales, ServiceAccountCreate(name="new"))
    await services.sharing.create_endpoint(
        sales,
        EndpointCreate(
            display_name="Orders",
            run_as_id=account.short_id,
            sql="SELECT * FROM prod.bronze.orders",
        ),
    )

    (endpoint,) = await call(client, "list_endpoints", project=sales)

    assert endpoint["missing_grants"] == [
        "Service account 'new' has no read access to table 'prod.bronze.orders'. An owner of "
        "the project can give it on the Access page"
    ]


@pytest.mark.usefixtures("orders")
async def test_nothing_is_shared_with_the_local_user(client: Client) -> None:
    assert await call(client, "list_shared_with_me") == []


async def test_call_endpoint(
    orders: tuple[str, str], sales: str, client: Client, query_engine: FakeQueryEngine
) -> None:
    result = await call(
        client,
        "call_endpoint",
        project=sales,
        endpoint=orders[1],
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


async def test_call_endpoint_never_returns_more_than_its_max(
    orders: tuple[str, str], sales: str, client: Client, query_engine: FakeQueryEngine
) -> None:
    await call(
        client,
        "call_endpoint",
        project=sales,
        endpoint=orders[1],
        parameters={"customer": "7"},
        max_rows=1000,
    )

    assert query_engine.runs[0][2] == 50


@pytest.fixture
async def shop(services: Services, session: AsyncSession, runtime: Runtime, sales: str) -> str:
    """Ingestion Shop: Shop DB's public.orders into prod.shop_raw. Its id."""
    connections = runtime.connections(session, LOCAL_PRINCIPAL)
    connection = await connections.create(
        sales,
        TypeAdapter(ConnectionCreate).validate_python(
            {
                "kind": "postgres",
                "display_name": "Shop DB",
                "settings": {"host": "db", "database": "shop", "user": "reader"},
                "secret": "s3cret",
            }
        ),
    )
    accounts = runtime.service_accounts(session, LOCAL_PRINCIPAL)
    account = await accounts.create(sales, ServiceAccountCreate(name="etl"))
    ingestion = await services.ingestions.create(
        sales,
        IngestionCreate.model_validate(
            {
                "display_name": "Shop",
                "connection_id": connection.short_id,
                "catalog": "prod",
                "namespace": "shop_raw",
                "run_as_id": account.short_id,
                "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
            }
        ),
    )
    return ingestion.short_id


async def test_list_ingestions(shop: str, sales: str, client: Client) -> None:
    assert await call(client, "list_ingestions", project=sales) == [
        {
            "id": shop,
            "display_name": "Shop",
            "connection": "Shop DB",
            "source": {
                "kind": "postgres",
                "db_schema": "public",
                "tables": [
                    {"name": "orders", "mode": "replace", "primary_key": [], "cursor": None}
                ],
            },
            "target": "prod.shop_raw",
            "missing_grants": [
                "Service account 'etl' has no write access to namespace 'prod.shop_raw'. An "
                "owner of the project can give it on the Access page"
            ],
        }
    ]


async def test_run_ingestion_and_follow_it(
    shop: str, sales: str, client: Client, session: AsyncSession
) -> None:
    started = await call(client, "run_ingestion", project=sales, ingestion=shop)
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
    (latest,) = await call(client, "list_runs", project=sales, ingestion=shop)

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
            "Namespace 'prod.gold' not found",
        ),
        (
            "describe_table",
            {"project": "sales", "catalog": "prod", "namespace": ["bronze"], "table": "nope"},
            "Table 'prod.bronze.nope' not found",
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
            {"project": "sales", "endpoint": "orders"},
            "Give a value for the parameter customer",
        ),
        (
            "call_endpoint",
            {
                "project": "sales",
                "endpoint": "orders",
                "parameters": {"customer": 1.5},
            },
            "The parameter customer: expected a whole number",
        ),
        (
            "call_endpoint",
            {
                "project": "sales",
                "endpoint": "orders",
                "parameters": {"region": "eu"},
            },
            "no parameter region",
        ),
        (
            "call_endpoint",
            {"project": "sales", "endpoint": "nope"},
            "Endpoint 'nope' not found",
        ),
    ],
)
async def test_errors_reach_the_agent(
    client: Client,
    sales: str,
    orders: tuple[str, str],
    tool: str,
    arguments: dict[str, Any],
    message: str,
) -> None:
    ids = {"sales": sales, "orders": orders[1]}
    named = {
        key: ids.get(value, value) if key in ("project", "endpoint") else value
        for key, value in arguments.items()
    }

    result = await client.call_tool(tool, named)

    assert result.is_error
    assert message in str(result.content)


async def test_empty_namespace_is_rejected(sales: str, client: Client) -> None:
    result = await client.call_tool(
        "list_tables", {"project": sales, "catalog": "prod", "namespace": []}
    )

    assert result.is_error
