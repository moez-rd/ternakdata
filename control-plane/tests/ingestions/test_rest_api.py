"""Ingestions that read a REST API."""

from dataclasses import replace
from typing import Any

import httpx
import pytest

from tests.conftest import RUN_ENVIRONMENT, FakeOrchestrator, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
INGESTIONS = f"{PROJECT}/ingestions"
ORDERS = {
    "name": "orders",
    "path": "orders",
    "mode": "merge",
    "primary_key": ["id"],
    "cursor": {"field": "updated_at", "param": "updated_since", "initial_value": "2026-01-01"},
}
ITEMS = {"name": "order_items", "path": "orders/{orders.id}/items", "mode": "append"}
SHOP = {
    "display_name": "shop",
    "connection_id": "@shop-api",
    "catalog": "lab",
    "namespace": "shop_raw",
    "run_as_id": "@etl",
    "source": {"kind": "rest_api", "resources": [ORDERS, ITEMS]},
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab, REST connection shop-api and PostgreSQL one db."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await give(client, "etl", "write", "lab")
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "shop-api",
            "kind": "rest_api",
            "settings": {
                "base_url": "https://api.example.com/v1",
                "auth": {"type": "bearer"},
                "headers": {"Accept": "application/json"},
            },
            "secret": "t0ken",
        },
    )
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "pg-db",
            "kind": "postgres",
            "settings": {"host": "db", "database": "shop", "user": "reader"},
            "secret": "x",
        },
    )


async def create(client: httpx.AsyncClient, **change: Any) -> httpx.Response:
    return await client.post(INGESTIONS, json=SHOP | change)


async def test_create(client: httpx.AsyncClient) -> None:
    response = await create(client)

    assert response.status_code == 201, response.text
    source = response.json()["source"]
    assert [r["name"] for r in source["resources"]] == ["orders", "order_items"]
    assert source["resources"][0]["paginator"] == {"type": "auto"}
    assert source["resources"][0]["max_nesting"] == 1


@pytest.mark.parametrize(
    "resources",
    [
        [],
        [ORDERS | {"primary_key": []}],
        [ORDERS | {"mode": "replace"}],
        [ORDERS | {"path": "https://evil.example.com/orders"}],
        [ORDERS | {"path": "orders/{id}"}],
        [ORDERS, ITEMS | {"path": "orders/{orders.meta.id}/items"}],
        [ORDERS, ORDERS],
        [ITEMS],
        [ORDERS, ITEMS, ITEMS | {"name": "deeper", "path": "items/{order_items.id}"}],
        [ORDERS, ITEMS | {"cursor": ORDERS["cursor"]}],
        [ORDERS | {"max_nesting": 4}],
        [ORDERS | {"paginator": {"type": "link"}}],
        [ORDERS | {"cursor": {"field": "updated_at", "param": "since"}}],
        [ORDERS | {"params": {"updated_since": "x"}}],
    ],
)
async def test_invalid_resources_are_rejected(client: httpx.AsyncClient, resources: list) -> None:
    response = await create(client, source={"kind": "rest_api", "resources": resources})

    assert response.status_code == 422, response.text


async def test_the_source_matches_the_connection(client: httpx.AsyncClient) -> None:
    tables = {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]}

    wrong_source = await create(client, source=tables)
    wrong_connection = await create(client, connection_id="@pg-db")
    await create(client)
    changed = await client.patch(f"{INGESTIONS}/@shop", json={"connection_id": "@pg-db"})
    both = await client.patch(
        f"{INGESTIONS}/@shop", json={"connection_id": "@pg-db", "source": tables}
    )

    assert wrong_source.status_code == 400
    assert wrong_connection.status_code == 400
    assert changed.status_code == 400
    assert both.status_code == 200
    assert both.json()["source"] == tables | {"db_schema": "public"} | {
        "tables": [{"name": "orders", "mode": "replace", "primary_key": [], "cursor": None}]
    }


async def test_spec_of_a_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, app: Any
) -> None:
    await create(client)
    app.state.runtime = replace(
        app.state.runtime, run_environment=replace(RUN_ENVIRONMENT, allow_private_sources=True)
    )
    queued = await client.post(f"{INGESTIONS}/@shop/runs", json={"tables": ["orders"]})

    spec = (await orchestrator.claimed_spec(queued.json()["id"]))["spec"]

    assert (spec["kind"], spec["secret"], spec["allow_private"]) == ("rest_api", "t0ken", True)
    assert spec["settings"] == {
        "base_url": "https://api.example.com/v1",
        "auth": {"type": "bearer"},
        "headers": {"Accept": "application/json"},
        "check_path": None,
    }
    assert [r["name"] for r in spec["source"]["resources"]] == ["orders", "order_items"]
    assert spec["select"] == ["orders"]


async def test_a_run_of_a_resource_it_does_not_have(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.post(f"{INGESTIONS}/@shop/runs", json={"tables": ["payments"]})

    assert response.status_code == 400
