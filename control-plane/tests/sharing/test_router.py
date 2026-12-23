from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.ports import QueryResult, ResultColumn
from tests.conftest import FakeCatalogServer, FakeQueryEngine, give, make_table

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
ENDPOINTS = f"{PROJECT}/endpoints"
COLLECTIONS = f"{PROJECT}/collections"
PARTNERS = f"{COLLECTIONS}/@partners"
SQL = "SELECT * FROM lab.shop.orders WHERE customer_id = :customer AND day >= :since"
ORDERS: dict[str, Any] = {
    "display_name": "orders",
    "description": "A customer's orders",
    "run_as_id": "@reader",
    "sql": SQL,
    "parameters": [
        {"name": "customer", "type": "integer"},
        {"name": "since", "type": "date", "default": "2026-01-01"},
    ],
    "max_rows": 100,
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalog lab, holding shop.orders, service account reader, which may
    read it, and collection partners."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post(f"{PROJECT}/service-accounts", json={"name": "reader"})
    lab = await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    catalog_server.add_table(UUID(lab.json()["id"]), make_table(("shop",)))
    await give(client, "reader", "read", "lab")
    response = await client.post(COLLECTIONS, json={"display_name": "partners"})
    assert response.status_code == 201, response.text


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(ENDPOINTS, json=ORDERS | change)
    assert response.status_code == 201, response.text
    return response.json()


async def names(client: httpx.AsyncClient, url: str) -> list[str]:
    response = await client.get(url)
    assert response.status_code == 200, response.text
    return [each["display_name"] for each in response.json()]


# --- Collections ----------------------------------------------------------------------


async def test_a_collection_is_read_over_http_by_default(client: httpx.AsyncClient) -> None:
    collection = (await client.get(PARTNERS)).json()

    assert (collection["display_name"], collection["description"]) == ("partners", "")
    assert collection["protocols"] == ["http"]
    assert await names(client, COLLECTIONS) == ["partners"]


async def test_protocols_are_listed(client: httpx.AsyncClient) -> None:
    protocols = (await client.get("/api/v1/sharing-protocols")).json()

    assert [(p["kind"], p["objects"]) for p in protocols] == [("http", ["query_endpoint"])]


@pytest.mark.parametrize("protocols", [["ftp"], ["http", "http"]])
async def test_unknown_or_repeated_protocols_are_refused(
    client: httpx.AsyncClient, protocols: list[str]
) -> None:
    response = await client.patch(PARTNERS, json={"protocols": protocols})

    assert response.status_code == 422


async def test_deleting_a_collection_keeps_its_endpoints(client: httpx.AsyncClient) -> None:
    await create(client)
    await client.put(f"{PARTNERS}/endpoints/@orders")

    updated = await client.patch(PARTNERS, json={"description": "For partners", "protocols": []})
    deleted = await client.delete(PARTNERS)

    assert updated.status_code == 200, updated.text
    assert (updated.json()["description"], updated.json()["protocols"]) == ("For partners", [])
    assert deleted.status_code == 204
    assert (await client.get(PARTNERS)).status_code == 404
    assert (await client.get(f"{ENDPOINTS}/@orders")).json()["collections"] == []


async def test_an_endpoint_in_several_collections(client: httpx.AsyncClient) -> None:
    await client.post(COLLECTIONS, json={"display_name": "Finance"})
    created = await create(client)
    assert created["collections"] == []

    # Putting it in twice is the same as once.
    for collection in ("@partners", "@Finance", "@Finance"):
        added = await client.put(f"{COLLECTIONS}/{collection}/endpoints/@orders")
        assert added.status_code == 204, added.text
    changed = await client.patch(f"{ENDPOINTS}/@orders", json={"max_rows": 7})

    assert [c["display_name"] for c in changed.json()["collections"]] == ["Finance", "partners"]
    for collection in ("@partners", "@Finance"):
        held = await client.get(f"{COLLECTIONS}/{collection}/endpoints")
        assert held.json() == [changed.json()]

    removed = await client.delete(f"{PARTNERS}/endpoints/@orders")
    again = await client.delete(f"{PARTNERS}/endpoints/@orders")
    assert (removed.status_code, again.status_code) == (204, 404)
    assert again.json()["detail"] == "Endpoint 'orders' is not in collection 'partners'"
    assert await names(client, f"{PARTNERS}/endpoints") == []
    assert await names(client, f"{COLLECTIONS}/@Finance/endpoints") == ["orders"]


async def test_a_collection_holds_endpoints_of_its_project_only(
    client: httpx.AsyncClient,
) -> None:
    created = await create(client)
    await client.post("/api/v1/projects", json={"display_name": "other"})
    other = "/api/v1/projects/@other/collections"
    await client.post(other, json={"display_name": "theirs"})

    response = await client.put(f"{other}/@theirs/endpoints/{created['id']}")

    assert response.status_code == 404
    assert response.json()["detail"] == (f"Endpoint '{created['id']}' not found in project 'other'")


# --- Defining endpoints ----------------------------------------------------------------


async def test_create_and_read(client: httpx.AsyncClient) -> None:
    created = await create(client)

    assert created["display_name"] == "orders"
    assert created["sql"] == SQL
    assert created["parameters"] == [
        {"name": "customer", "type": "integer", "default": None, "description": ""},
        {"name": "since", "type": "date", "default": "2026-01-01", "description": ""},
    ]
    assert (await client.get(f"{ENDPOINTS}/@orders")).json() == created
    assert [e["display_name"] for e in (await client.get(ENDPOINTS)).json()] == ["orders"]


@pytest.mark.parametrize(
    ("sql", "parameters", "message"),
    [
        (SQL, [{"name": "customer", "type": "integer"}], "uses :since: add it"),
        (
            "SELECT * FROM lab.shop.orders",
            [{"name": "customer", "type": "integer"}],
            "does not use the parameter customer",
        ),
        ("SELECT * FROM lab.shop.orders WHERE id = ?", [], "? is not allowed"),
        (
            "SELECT identifier(:c) FROM lab.shop.orders",
            [{"name": "c", "type": "string"}],
            "cannot name a table or a column",
        ),
        ("SELECT * FROM other.shop.orders", [], "with a catalog of this project"),
        ("DROP TABLE lab.shop.orders", [], "Only queries that read data"),
    ],
)
async def test_queries_that_cannot_be_endpoints(
    client: httpx.AsyncClient, sql: str, parameters: list[dict[str, Any]], message: str
) -> None:
    response = await client.post(ENDPOINTS, json=ORDERS | {"sql": sql, "parameters": parameters})

    assert response.status_code == 400
    assert message in response.json()["detail"]


@pytest.mark.parametrize(
    "parameters",
    [
        [{"name": "format", "type": "string"}],
        [{"name": "Customer", "type": "integer"}],
        [{"name": "customer", "type": "integer", "default": "many"}],
        [{"name": "customer", "type": "integer"}, {"name": "customer", "type": "string"}],
        [{"name": "customer", "type": "uuid"}],
    ],
)
async def test_parameters_that_cannot_be(
    client: httpx.AsyncClient, parameters: list[dict[str, Any]]
) -> None:
    response = await client.post(
        ENDPOINTS,
        json=ORDERS | {"sql": "SELECT :customer FROM lab.shop.orders", "parameters": parameters},
    )

    assert response.status_code == 422


async def test_update(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.patch(
        f"{ENDPOINTS}/@orders",
        json={
            "display_name": "All orders",
            "sql": "SELECT * FROM lab.shop.orders LIMIT :n",
            "parameters": [{"name": "n", "type": "integer", "default": "10"}],
            "max_rows": 5,
        },
    )

    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["display_name"] == "All orders"
    assert updated["parameters"][0]["name"] == "n"
    assert updated["max_rows"] == 5
    assert updated["description"] == "A customer's orders"


async def test_a_new_query_is_checked_against_the_parameters_it_keeps(
    client: httpx.AsyncClient,
) -> None:
    await create(client)

    response = await client.patch(
        f"{ENDPOINTS}/@orders", json={"sql": "SELECT * FROM lab.shop.orders"}
    )

    assert response.status_code == 400
    assert "does not use the parameters customer, since" in response.json()["detail"]
    assert (await client.get(f"{ENDPOINTS}/@orders")).json()["sql"] == SQL


async def test_delete(client: httpx.AsyncClient) -> None:
    await create(client)
    await client.put(f"{PARTNERS}/endpoints/@orders")

    assert (await client.delete(f"{ENDPOINTS}/@orders")).status_code == 204
    assert (await client.get(f"{ENDPOINTS}/@orders")).status_code == 404
    assert await names(client, f"{PARTNERS}/endpoints") == []


# --- Calling them ----------------------------------------------------------------------


async def test_call(client: httpx.AsyncClient, query_engine: FakeQueryEngine) -> None:
    await create(client)

    response = await client.get(f"{ENDPOINTS}/@orders/data", params={"customer": "42"})

    assert response.status_code == 200, response.text
    assert response.json() == {
        "columns": [{"name": "one", "type": "int"}],
        "rows": [{"one": 1}],
        "truncated": False,
    }
    ((catalogs, sql, max_rows),) = query_engine.runs
    assert [c.name for c in catalogs] == ["lab"]
    assert sql == SQL
    assert max_rows == 100
    # Typed, for the engine to bind; the default where none was given.
    assert query_engine.args == [{"customer": 42, "since": date(2026, 1, 1)}]


@pytest.mark.parametrize(("limit", "rows"), [("5", 5), ("1000", 100)])
async def test_a_limit_lowers_max_rows_but_never_raises_it(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine, limit: str, rows: int
) -> None:
    await create(client)

    await client.get(f"{ENDPOINTS}/@orders/data", params={"customer": "42", "limit": limit})

    assert query_engine.runs[0][2] == rows


async def test_every_type(client: httpx.AsyncClient, query_engine: FakeQueryEngine) -> None:
    await create(
        client,
        sql="SELECT :s, :i, :n, :b, :d FROM lab.shop.orders",
        parameters=[
            {"name": "s", "type": "string"},
            {"name": "i", "type": "integer"},
            {"name": "n", "type": "number"},
            {"name": "b", "type": "boolean"},
            {"name": "d", "type": "date"},
        ],
    )

    response = await client.get(
        f"{ENDPOINTS}/@orders/data",
        params={"s": "x' OR 1=1", "i": "-7", "n": "12.50", "b": "TRUE", "d": "2026-12-31"},
    )

    assert response.status_code == 200, response.text
    assert query_engine.args == [
        {"s": "x' OR 1=1", "i": -7, "n": Decimal("12.50"), "b": True, "d": date(2026, 12, 31)}
    ]


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "Give a value for the parameter customer"),
        ({"customer": "x"}, "The parameter customer: expected a whole number"),
        ({"customer": "1", "since": "31/12/2026"}, "The parameter since: expected a date"),
        ({"customer": "1", "region": "eu"}, "no parameter region: it takes customer, since"),
        ([("customer", "1"), ("customer", "2")], "Give each parameter once: customer"),
    ],
)
async def test_wrong_values(
    client: httpx.AsyncClient,
    query_engine: FakeQueryEngine,
    params: Any,
    message: str,
) -> None:
    await create(client)

    response = await client.get(f"{ENDPOINTS}/@orders/data", params=params)

    assert response.status_code == 400
    assert message in response.json()["detail"]
    assert query_engine.runs == []


async def test_json_rows_are_objects(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine
) -> None:
    await create(client)
    query_engine.result = QueryResult(
        columns=[ResultColumn("total", "decimal(28,2)"), ResultColumn("id", "bigint")],
        rows=[["148000.00", 104], [None, 105]],
        truncated=True,
    )

    response = await client.get(f"{ENDPOINTS}/@orders/data", params={"customer": "42"})

    assert response.json() == {
        "columns": [{"name": "total", "type": "decimal(28,2)"}, {"name": "id", "type": "bigint"}],
        "rows": [{"total": "148000.00", "id": 104}, {"total": None, "id": 105}],
        "truncated": True,
    }


async def test_two_columns_of_one_name_are_refused_as_json_only(
    client: httpx.AsyncClient, query_engine: FakeQueryEngine
) -> None:
    await create(client)
    query_engine.result = QueryResult(
        columns=[ResultColumn(name, "bigint") for name in ("id", "total", "id")],
        # No row either: the answer does not depend on the data.
        rows=[],
        truncated=False,
    )

    as_json = await client.get(f"{ENDPOINTS}/@orders/data", params={"customer": "42"})
    as_csv = await client.get(
        f"{ENDPOINTS}/@orders/data", params={"customer": "42", "format": "csv"}
    )

    assert (as_json.status_code, as_json.json()["detail"]) == (
        409,
        "The endpoint's query returns more than one column named id: "
        "give each its own name with an alias (AS)",
    )
    assert (as_csv.status_code, as_csv.text) == (200, "id,total,id\r\n")


async def test_csv(client: httpx.AsyncClient, query_engine: FakeQueryEngine) -> None:
    await create(client)
    query_engine.result = QueryResult(
        columns=[
            ResultColumn("id", "bigint"),
            ResultColumn("note", "string"),
            ResultColumn("paid", "boolean"),
            ResultColumn("tags", "array<string>"),
        ],
        rows=[[1, 'say "hi", then go', True, ["a", "b"]], [2, None, False, []]],
        truncated=True,
    )

    response = await client.get(
        f"{ENDPOINTS}/@orders/data", params={"customer": "42", "format": "csv"}
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["x-result-truncated"] == "true"
    assert response.text == (
        'id,note,paid,tags\r\n1,"say ""hi"", then go",true,"[""a"", ""b""]"\r\n2,,false,[]\r\n'
    )


async def test_a_query_whose_catalog_is_gone_cannot_run(
    client: httpx.AsyncClient, session: AsyncSession, query_engine: FakeQueryEngine
) -> None:
    await create(client)
    await session.execute(update(Catalog).values(status=CatalogStatus.FAILED))

    response = await client.get(f"{ENDPOINTS}/@orders/data", params={"customer": "42"})

    assert response.status_code == 409
    assert "cannot run now" in response.json()["detail"]
    assert query_engine.runs == []


# --- Consumers -------------------------------------------------------------------------


async def test_consumers(client: httpx.AsyncClient) -> None:
    consumers = f"{PARTNERS}/consumers"

    added = await client.post(consumers, json={"email": "Partner@Example.com"})

    assert added.status_code == 201, added.text
    assert added.json()["email"] == "partner@example.com"
    assert added.json()["pending"] is True
    assert [c["email"] for c in (await client.get(consumers)).json()] == ["partner@example.com"]
    assert (await client.post(consumers, json={"email": "partner@example.com"})).status_code == 409

    user_id = added.json()["user_id"]
    assert (await client.delete(f"{consumers}/{user_id}")).status_code == 204
    assert (await client.get(consumers)).json() == []
    assert (await client.delete(f"{consumers}/{user_id}")).status_code == 404


@pytest.mark.parametrize(
    ("body", "status"),
    [
        ({}, 422),
        ({"email": "pat@example.com", "service_account": "0123456789ab"}, 422),
        ({"name": "agent"}, 422),
        ({"service_account": "agent"}, 422),
        ({"service_account": "0123456789ab"}, 404),
    ],
)
async def test_invalid_consumer_is_rejected(
    client: httpx.AsyncClient, body: dict, status: int
) -> None:
    assert (await client.post(f"{PARTNERS}/consumers", json=body)).status_code == status


async def test_nothing_is_shared_with_the_local_user(client: httpx.AsyncClient) -> None:
    await create(client)
    await client.put(f"{PARTNERS}/endpoints/@orders")

    assert (await client.get("/api/v1/collections")).json() == []
