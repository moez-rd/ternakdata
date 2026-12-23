from uuid import UUID

import httpx
import pytest

from control_plane.ports import (
    QueryEngineError,
    QueryFailedError,
    QueryResult,
    ResultColumn,
    UnknownCatalogError,
)
from tests.conftest import FakeCatalogServer, FakeQueryEngine, make_table

pytestmark = pytest.mark.anyio

QUERY = "/api/v1/projects/@sales/query"
SQL = "SELECT * FROM prod.bronze.orders"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs prod (active), holding bronze.orders, and broken (failed)."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    prod = await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "prod", "sql_name": "prod"}
    )
    catalog_server.add_table(UUID(prod.json()["id"]), make_table())
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "broken", "sql_name": "broken"}
    )
    catalog_server.fail = False


async def test_run(client: httpx.AsyncClient, query_engine: FakeQueryEngine) -> None:
    query_engine.result = QueryResult(
        columns=[ResultColumn("id", "bigint"), ResultColumn("amount", "decimal(10,2)")],
        rows=[[1, "15000.00"], [2, None]],
        truncated=True,
    )

    response = await client.post(QUERY, json={"sql": SQL, "max_rows": 2})

    assert response.status_code == 200
    assert response.json() == {
        "columns": [{"name": "id", "type": "bigint"}, {"name": "amount", "type": "decimal(10,2)"}],
        "rows": [[1, "15000.00"], [2, None]],
        "truncated": True,
    }
    ((catalogs, sql, max_rows),) = query_engine.runs
    # Only active catalogs are set up for the query.
    assert ([c.name for c in catalogs], sql, max_rows) == (["prod"], SQL, 2)


async def test_max_rows_defaults_to_1000(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine
) -> None:
    await client.post(QUERY, json={"sql": SQL})

    assert query_engine.runs[0][2] == 1000


@pytest.mark.parametrize(
    "body", [{"sql": ""}, {"sql": SQL, "max_rows": 0}, {"sql": SQL, "max_rows": 10_001}, {}]
)
async def test_invalid_body_is_rejected(client: httpx.AsyncClient, body: dict) -> None:
    assert (await client.post(QUERY, json=body)).status_code == 422


async def test_refused_query_never_reaches_the_engine(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine
) -> None:
    response = await client.post(QUERY, json={"sql": "SELECT * FROM broken.bronze.orders"})

    assert response.status_code == 400
    assert "with a catalog of this project" in response.json()["detail"]
    assert query_engine.runs == []


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (QueryFailedError("[TABLE_OR_VIEW_NOT_FOUND] The table or view cannot be found."), 400),
        (QueryEngineError("Could not reach the query engine"), 502),
    ],
)
async def test_engine_errors(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine, error: Exception, status_code: int
) -> None:
    query_engine.error = error

    response = await client.post(QUERY, json={"sql": SQL})

    assert (response.status_code, response.json()["detail"]) == (status_code, str(error))


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        (
            "WITH o AS (SELECT 1 AS id) SELECT * FROM o JOIN prod.bronze.Orders USING (id)",
            "Table prod.bronze.Orders not found, or you have no access",
        ),
        # A view it reads is on that catalog.
        ("SELECT * FROM lab.ops.recent", "Catalog prod not found, or you have no access"),
    ],
)
async def test_a_catalog_without_access_names_the_table(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine, sql: str, message: str
) -> None:
    body = {"display_name": "lab", "sql_name": "lab"}
    await client.post("/api/v1/projects/@sales/catalogs", json=body)
    query_engine.error = UnknownCatalogError("prod")

    response = await client.post(QUERY, json={"sql": sql})

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_unknown_project_returns_404(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/projects/@missing/query", json={"sql": "SELECT 1"})

    assert response.status_code == 404
