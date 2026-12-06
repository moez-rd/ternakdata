from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import pytest
from mcp import Client
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.mcp_server.server import Services, create_mcp_server
from control_plane.projects.schemas import ProjectCreate
from control_plane.projects.service import ProjectService
from tests.conftest import FakeCatalogServer, FakeObjectStorage, make_table

pytestmark = pytest.mark.anyio


@pytest.fixture
def services(
    session: AsyncSession, catalog_server: FakeCatalogServer, object_storage: FakeObjectStorage
) -> Services:
    return Services(
        projects=ProjectService(session, catalog_server, LOCAL_PRINCIPAL),
        catalogs=CatalogService(session, catalog_server, object_storage, LOCAL_PRINCIPAL),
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


async def test_every_tool_is_read_only(client: Client) -> None:
    tools = (await client.list_tools()).tools

    assert {tool.name for tool in tools} == {
        "list_projects",
        "list_catalogs",
        "list_namespaces",
        "list_tables",
        "describe_table",
    }
    for tool in tools:
        assert tool.annotations is not None
        assert tool.annotations.read_only_hint is True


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
    ],
)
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
