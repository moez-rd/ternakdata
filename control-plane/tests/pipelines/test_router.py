import asyncio
import uuid
from typing import Any

import httpx
import pytest

from control_plane.pipelines.launcher import RunLauncher
from control_plane.ports import RunOutcome
from tests.conftest import FakeCatalogServer, FakeIngestRunner

pytestmark = pytest.mark.anyio

PIPELINES = "/api/v1/projects/sales/pipelines"
TABLES = [
    {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"},
    {"name": "customers", "mode": "replace"},
]
SHOP = {
    "slug": "shop",
    "display_name": "Shop",
    "connection": "shop",
    "catalog": "lab",
    "namespace": "shop_raw",
    "tables": TABLES,
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs lab (active) and broken (failed), and connection shop."""
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})
    await client.post("/api/v1/projects/sales/catalogs", json={"slug": "lab", "display_name": "L"})
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/sales/catalogs", json={"slug": "broken", "display_name": "B"}
    )
    catalog_server.fail = False
    await client.post(
        "/api/v1/projects/sales/connections",
        json={
            "slug": "shop",
            "display_name": "Shop",
            "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
            "password": "s3cret",
        },
    )


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(PIPELINES, json=SHOP | change)
    assert response.status_code == 201, response.text
    return response.json()


async def run(client: httpx.AsyncClient, launcher: RunLauncher) -> dict[str, Any]:
    """Starts a run of shop, waits for it to end, and returns it."""
    started = await client.post(f"{PIPELINES}/shop/runs")
    assert started.status_code == 202, started.text
    await launcher.wait()
    return (await client.get(f"{PIPELINES}/shop/runs/{started.json()['id']}")).json()


# --- Pipelines --------------------------------------------------------------------------


async def test_create(client: httpx.AsyncClient) -> None:
    pipeline = await create(client)

    assert {k: pipeline[k] for k in ("slug", "connection", "source_schema", "catalog")} == {
        "slug": "shop",
        "connection": "shop",
        "source_schema": "public",
        "catalog": "lab",
    }
    assert pipeline["tables"] == [
        {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"},
        {"name": "customers", "mode": "replace", "primary_key": [], "cursor": None},
    ]


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, slug="crm", display_name="CRM")

    assert [p["slug"] for p in (await client.get(PIPELINES)).json()] == ["crm", "shop"]
    assert (await client.get(f"{PIPELINES}/shop")).json()["namespace"] == "shop_raw"
    assert (await client.get(f"{PIPELINES}/nope")).status_code == 404


@pytest.mark.parametrize(
    "tables",
    [
        [],
        [{"name": "orders", "mode": "merge", "cursor": "updated_at"}],
        [{"name": "orders", "mode": "merge", "primary_key": ["id"]}],
        [{"name": "orders", "mode": "replace", "cursor": "updated_at"}],
        [{"name": "orders", "mode": "upsert"}],
        [{"name": "orders; drop", "mode": "replace"}],
        [{"name": "orders", "mode": "replace"}, {"name": "orders", "mode": "append"}],
    ],
)
async def test_invalid_tables_are_rejected(client: httpx.AsyncClient, tables: list) -> None:
    assert (await client.post(PIPELINES, json=SHOP | {"tables": tables})).status_code == 422


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"connection": "crm"}, "Project 'sales' has no connection 'crm'"),
        ({"catalog": "prod"}, "Project 'sales' has no catalog 'prod'"),
        ({"catalog": "broken"}, "Catalog 'broken' is not active"),
    ],
)
async def test_references_must_exist(client: httpx.AsyncClient, change: dict, message: str) -> None:
    response = await client.post(PIPELINES, json=SHOP | change)

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_duplicate_slug_is_a_conflict(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.post(PIPELINES, json=SHOP)).status_code == 409


async def test_update(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.patch(
        f"{PIPELINES}/shop",
        json={"namespace": "shop_v2", "tables": [{"name": "orders", "mode": "append"}]},
    )

    assert response.status_code == 200
    assert response.json()["namespace"] == "shop_v2"
    assert response.json()["display_name"] == "Shop"
    assert [t["name"] for t in response.json()["tables"]] == ["orders"]


async def test_connection_in_use_cannot_be_deleted(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.delete("/api/v1/projects/sales/connections/shop")

    assert response.status_code == 409
    assert "used by pipelines" in response.json()["detail"]


async def test_delete_removes_its_runs(
    client: httpx.AsyncClient, run_launcher: RunLauncher
) -> None:
    await create(client)
    finished = await run(client, run_launcher)

    assert (await client.delete(f"{PIPELINES}/shop")).status_code == 204
    await create(client)
    response = await client.get(f"{PIPELINES}/shop/runs/{finished['id']}")
    assert response.status_code == 404


# --- Runs -------------------------------------------------------------------------------


async def test_run_succeeds(
    client: httpx.AsyncClient, run_launcher: RunLauncher, ingest_runner: FakeIngestRunner
) -> None:
    pipeline = await create(client)

    finished = await run(client, run_launcher)

    assert finished["status"] == "succeeded"
    assert finished["tables"] == [{"name": "orders", "rows": 3}]
    assert finished["error"] is None
    assert finished["started_at"] is not None and finished["finished_at"] is not None
    (spec,) = ingest_runner.specs
    assert spec["pipeline"] == f"pipeline_{uuid.UUID(pipeline['id']).hex}"
    assert spec["source"] == {
        "kind": "postgres",
        "host": "db.internal",
        "port": 5432,
        "database": "shop",
        "user": "reader",
        "password": "s3cret",
        "sslmode": "prefer",
        "db_schema": "public",
    }
    assert spec["tables"] == pipeline["tables"]
    target = spec["target"]
    assert target["catalog_uri"] == "http://lakekeeper.test/catalog"
    assert target["warehouse"].endswith("/lab")
    assert (target["namespace"], target["auth"]) == ("shop_raw", None)
    assert target["bucket"]
    assert spec["storage"]["secret_key"] == "storage-secret"


async def test_runs_keep_the_runner_name_when_the_slug_changes(
    client: httpx.AsyncClient, run_launcher: RunLauncher, ingest_runner: FakeIngestRunner
) -> None:
    await create(client)
    await run(client, run_launcher)
    await client.patch(f"{PIPELINES}/shop", json={"display_name": "Shop DB"})
    await run(client, run_launcher)

    first, second = ingest_runner.specs
    assert first["pipeline"] == second["pipeline"]


async def test_failed_run_says_why(
    client: httpx.AsyncClient, run_launcher: RunLauncher, ingest_runner: FakeIngestRunner
) -> None:
    await create(client)
    ingest_runner.outcome = RunOutcome(status="failed", error="OperationalError: refused")

    finished = await run(client, run_launcher)

    assert (finished["status"], finished["tables"], finished["error"]) == (
        "failed",
        None,
        "OperationalError: refused",
    )


async def test_one_run_at_a_time(
    client: httpx.AsyncClient, run_launcher: RunLauncher, ingest_runner: FakeIngestRunner
) -> None:
    await create(client)
    ingest_runner.gate = asyncio.Event()

    first = await client.post(f"{PIPELINES}/shop/runs")
    await ingest_runner.started.wait()  # the run is with the runner, held by the gate
    running = await client.get(f"{PIPELINES}/shop/runs/{first.json()['id']}")
    second = await client.post(f"{PIPELINES}/shop/runs")
    deleted = await client.delete(f"{PIPELINES}/shop")
    ingest_runner.gate.set()
    await run_launcher.wait()

    assert running.json()["status"] == "running"
    assert second.status_code == 409
    assert "already has a run in progress" in second.json()["detail"]
    assert deleted.status_code == 409
    # Once it has ended, the next one may start.
    assert (await run(client, run_launcher))["status"] == "succeeded"


async def test_list_runs_newest_first(client: httpx.AsyncClient, run_launcher: RunLauncher) -> None:
    await create(client)
    ids = [(await run(client, run_launcher))["id"] for _ in range(3)]

    listed = (await client.get(f"{PIPELINES}/shop/runs")).json()
    limited = (await client.get(f"{PIPELINES}/shop/runs", params={"limit": 1})).json()

    assert [r["id"] for r in listed] == ids[::-1]
    assert [r["id"] for r in limited] == ids[-1:]


async def test_runs_belong_to_their_pipeline(
    client: httpx.AsyncClient, run_launcher: RunLauncher
) -> None:
    await create(client)
    await create(client, slug="crm", display_name="CRM")
    finished = await run(client, run_launcher)

    assert (await client.get(f"{PIPELINES}/crm/runs/{finished['id']}")).status_code == 404
    assert (await client.get(f"{PIPELINES}/shop/runs/{uuid.uuid4()}")).status_code == 404
