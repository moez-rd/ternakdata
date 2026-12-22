import uuid
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import Principal
from control_plane.ingestions.models import Ingestion
from control_plane.runs.models import RunStatus
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, FakeOrchestrator

pytestmark = pytest.mark.anyio

INGESTIONS = "/api/v1/projects/@sales/ingestions"
RUNS = "/api/v1/projects/@sales/runs"
TABLES = [
    {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"},
    {"name": "customers", "mode": "replace"},
]
SHOP = {
    "display_name": "shop",
    "connection_id": "@shop",
    "catalog": "lab",
    "namespace": "shop_raw",
    "run_as_id": "@etl",
    "source": {"kind": "postgres", "tables": TABLES},
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs lab (active) and broken (failed), and connection shop."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "lab", "sql_name": "lab"}
    )
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "broken", "sql_name": "broken"}
    )
    catalog_server.fail = False
    await client.post(
        "/api/v1/projects/@sales/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(INGESTIONS, json=SHOP | change)
    assert response.status_code == 201, response.text
    return response.json()


async def queue(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    """Queues a run of shop and returns it."""
    response = await client.post(f"{INGESTIONS}/@shop/runs", json=body or None)
    assert response.status_code == 202, response.text
    return response.json()


async def get_run(client: httpx.AsyncClient, run_id: str) -> dict[str, Any]:
    return (await client.get(f"{RUNS}/{run_id}")).json()


# --- Ingestions --------------------------------------------------------------------------


async def test_create(client: httpx.AsyncClient) -> None:
    ingestion = await create(client)

    assert {k: ingestion[k] for k in ("display_name", "catalog")} == {
        "display_name": "shop",
        "catalog": "lab",
    }
    assert ingestion["connection"]["display_name"] == "shop"
    assert ingestion["source"] == {
        "kind": "postgres",
        "db_schema": "public",
        "tables": [
            {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"},
            {"name": "customers", "mode": "replace", "primary_key": [], "cursor": None},
        ],
    }
    assert ingestion["tables"] == ["orders", "customers"]


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, display_name="crm")

    assert [p["display_name"] for p in (await client.get(INGESTIONS)).json()] == ["crm", "shop"]
    assert (await client.get(f"{INGESTIONS}/@shop")).json()["namespace"] == "shop_raw"
    assert (await client.get(f"{INGESTIONS}/@nope")).status_code == 404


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
    source = {"kind": "postgres", "tables": tables}
    assert (await client.post(INGESTIONS, json=SHOP | {"source": source})).status_code == 422


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"connection_id": "@crm"}, "Project 'sales' has no connection '000000000000'"),
        ({"catalog": "prod"}, "Project 'sales' has no catalog 'prod'"),
        ({"catalog": "broken"}, "Catalog 'broken' is not active"),
    ],
)
async def test_references_must_exist(client: httpx.AsyncClient, change: dict, message: str) -> None:
    response = await client.post(INGESTIONS, json=SHOP | change)

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_duplicate_name_is_a_conflict(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.post(INGESTIONS, json=SHOP)).status_code == 409


async def test_update(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.patch(
        f"{INGESTIONS}/@shop",
        json={
            "namespace": "shop_v2",
            "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "append"}]},
        },
    )

    assert response.status_code == 200
    assert response.json()["namespace"] == "shop_v2"
    assert response.json()["display_name"] == "shop"
    assert [t["name"] for t in response.json()["source"]["tables"]] == ["orders"]


async def test_connection_in_use_cannot_be_deleted(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.delete("/api/v1/projects/@sales/connections/@shop")

    assert response.status_code == 409
    assert "used by ingestions" in response.json()["detail"]


async def test_cannot_remove_a_table_selected_by_a_job(client: httpx.AsyncClient) -> None:
    await create(client)
    job = await client.post(
        "/api/v1/projects/@sales/jobs",
        json={
            "display_name": "customers-sync",
            "target": {"kind": "ingestion", "id": "@shop"},
            "parameters": {"tables": ["customers"]},
        },
    )
    assert job.status_code == 201, job.text

    response = await client.patch(
        f"{INGESTIONS}/@shop",
        json={"source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "append"}]}},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == (
        "Job 'customers-sync' selects table customers, which is no longer in ingestion 'shop'"
    )


async def test_delete_removes_its_runs(client: httpx.AsyncClient) -> None:
    await create(client)
    run = await queue(client)
    await client.post(f"{RUNS}/{run['id']}/cancel")

    assert (await client.delete(f"{INGESTIONS}/@shop")).status_code == 204
    await create(client)
    response = await client.get(f"{RUNS}/{run['id']}")
    assert response.status_code == 404


# --- Runs -------------------------------------------------------------------------------


async def test_run_is_queued(client: httpx.AsyncClient) -> None:
    ingestion = await create(client)

    run = await queue(client)

    assert run["target"] == {
        "kind": "ingestion",
        "id": ingestion["id"],
        "display_name": "shop",
    }
    assert (run["status"], run["parameters"]) == ("queued", {"full_refresh": False})
    # Authentication is off in these tests: the local user is no one's account.
    assert run["started_by"] is None
    assert run["started_at"] is None and run["finished_at"] is None


async def test_run_names_who_started_it(
    app: FastAPI, client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client)
    ada = User(email="ada@example.com", display_name="Ada Lovelace", is_platform_admin=True)
    session.add(ada)
    await session.commit()
    # As in a request of its own: Ada is not read yet.
    session.expunge_all()
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id=ada.id,
        username="ada",
        display_name="Ada Lovelace",
        email="ada@example.com",
        groups=(),
        is_platform_admin=True,
    )

    run = await queue(client)

    assert run["started_by"] == {
        "display_name": "Ada Lovelace",
        "email": "ada@example.com",
        "name": None,
    }
    assert (await get_run(client, run["id"]))["started_by"] == run["started_by"]


async def test_spec_of_a_claimed_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, session: AsyncSession
) -> None:
    ingestion = await create(client)
    run = await queue(client)

    queued = await orchestrator.spec(run["id"])
    body = await orchestrator.claimed_spec(run["id"])

    # Only for a run the orchestrator has claimed: the spec holds secrets.
    assert queued.status_code == 409
    assert (body["runner"], body["internet"]) == ("dlt", "run")
    spec = body["spec"]
    # The runner names its state after the full UUID.
    full = await session.scalar(select(Ingestion.id).where(Ingestion.short_id == ingestion["id"]))
    assert full is not None
    assert spec["ingestion"] == f"ingestion_{full.hex}"
    assert (spec["kind"], spec["secret"], spec["allow_private"]) == ("postgres", "s3cret", False)
    assert spec["settings"] == {
        "host": "db.internal",
        "port": 5432,
        "database": "shop",
        "user": "reader",
        "sslmode": "prefer",
    }
    assert spec["source"] == {"db_schema": "public", "tables": ingestion["source"]["tables"]}
    assert spec["select"] is None
    assert spec["full_refresh"] is False
    target = spec["target"]
    assert (target["kind"], target["catalog_uri"]) == ("tables", "http://lakekeeper.test/catalog")
    assert target["warehouse"].endswith("/lab")
    assert target["namespace"] == "shop_raw"
    assert set(target["auth"]) == {"token", "exchange_url"}
    assert target["bucket"]
    assert target["storage"]["session_token"] == "temporary-session"


async def test_run_of_some_tables(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    unknown = await client.post(f"{INGESTIONS}/@shop/runs", json={"tables": ["payments"]})
    run = await queue(client, tables=["customers"])
    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]

    assert unknown.status_code == 400
    assert unknown.json()["detail"] == "Ingestion 'shop' has no table payments"
    assert run["parameters"] == {"tables": ["customers"], "full_refresh": False}
    assert spec["select"] == ["customers"]


async def test_full_refresh(client: httpx.AsyncClient, orchestrator: FakeOrchestrator) -> None:
    await create(client)

    run = await queue(client, tables=["orders"], full_refresh=True)
    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]

    assert run["parameters"] == {"tables": ["orders"], "full_refresh": True}
    assert (spec["select"], spec["full_refresh"]) == (["orders"], True)


async def test_tables_gone_since_queued_fail_the_spec(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run = await queue(client, tables=["customers"])
    await client.patch(
        f"{INGESTIONS}/@shop", json={"source": {"kind": "postgres", "tables": TABLES[:1]}}
    )

    await orchestrator.claim(run["id"])
    response = await orchestrator.spec(run["id"])

    assert response.status_code == 422
    assert response.json()["detail"] == "None of the tables asked for is in the ingestion any more"


async def test_runs_keep_the_runner_name_when_the_name_changes(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    first = await queue(client)
    first_spec = (await orchestrator.claimed_spec(first["id"]))["spec"]
    await orchestrator.finish(first["id"], RunStatus.SUCCEEDED)
    await client.patch(f"{INGESTIONS}/@shop", json={"display_name": "Shop DB"})
    second = (await client.post(f"{INGESTIONS}/@Shop DB/runs")).json()

    second_spec = (await orchestrator.claimed_spec(second["id"]))["spec"]

    assert first_spec["ingestion"] == second_spec["ingestion"]


async def test_finished_run_shows_how_it_went(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run = await queue(client)
    await orchestrator.claim(run["id"])
    await orchestrator.finish(
        run["id"], RunStatus.SUCCEEDED, result={"tables": [{"name": "orders", "rows": 3}]}
    )

    finished = await get_run(client, run["id"])

    assert finished["status"] == "succeeded"
    assert finished["result"] == {"tables": [{"name": "orders", "rows": 3}]}
    assert finished["started_at"] is not None and finished["finished_at"] is not None


async def test_a_result_of_unknown_shape_breaks_no_list(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    added = await queue(client)
    await orchestrator.claim(added["id"])
    await orchestrator.finish(
        added["id"],
        RunStatus.SUCCEEDED,
        result={"tables": [{"name": "orders", "rows": 3}], "seconds": 12},
    )
    odd = await queue(client)
    await orchestrator.claim(odd["id"])
    await orchestrator.finish(odd["id"], RunStatus.SUCCEEDED, result={"anything": [1]})

    with_field = await get_run(client, added["id"])
    unknown = await get_run(client, odd["id"])

    assert with_field["result"] == {"tables": [{"name": "orders", "rows": 3}]}
    assert unknown["result"] is None


async def test_one_running_and_one_queued_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    first = await queue(client)
    waiting = await client.post(f"{INGESTIONS}/@shop/runs")
    await orchestrator.claim(first["id"])
    second = await client.post(f"{INGESTIONS}/@shop/runs")
    third = await client.post(f"{INGESTIONS}/@shop/runs")
    deleted = await client.delete(f"{INGESTIONS}/@shop")

    assert waiting.status_code == 409
    assert waiting.json()["detail"] == "Ingestion 'shop' already has a run waiting"
    # Once the first is running, one more may wait its turn.
    assert second.status_code == 202
    assert third.status_code == 409
    assert deleted.status_code == 409


async def test_cancel_a_queued_run(client: httpx.AsyncClient) -> None:
    await create(client)
    run = await queue(client)

    cancelled = await client.post(f"{RUNS}/{run['id']}/cancel")
    again = await client.post(f"{RUNS}/{run['id']}/cancel")

    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["finished_at"] is not None
    assert again.status_code == 409
    # The ingestion is free again.
    assert (await queue(client))["status"] == "queued"


async def test_cancel_a_running_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run = await queue(client)
    await orchestrator.claim(run["id"])

    response = await client.post(f"{RUNS}/{run['id']}/cancel")

    # Still running until the orchestrator has stopped it.
    assert response.status_code == 200
    assert response.json()["status"] == "running"
    assert response.json()["cancel_requested_at"] is not None


async def test_logs_in_order(client: httpx.AsyncClient, orchestrator: FakeOrchestrator) -> None:
    await create(client)
    run = await queue(client)
    await orchestrator.claim(run["id"])
    await orchestrator.log(run["id"], "one\n", "two\n", "three\n")
    logs = f"{RUNS}/{run['id']}/logs"

    everything = (await client.get(logs)).json()
    since = (await client.get(logs, params={"after": 1, "limit": 1})).json()

    assert [(log["seq"], log["text"]) for log in everything] == [
        (1, "one\n"),
        (2, "two\n"),
        (3, "three\n"),
    ]
    assert [log["seq"] for log in since] == [2]


async def test_list_runs_newest_first(client: httpx.AsyncClient) -> None:
    await create(client)
    ids = []
    for _ in range(3):
        run = await queue(client)
        await client.post(f"{RUNS}/{run['id']}/cancel")
        ids.append(run["id"])

    listed = (await client.get(f"{INGESTIONS}/@shop/runs")).json()
    limited = (await client.get(f"{INGESTIONS}/@shop/runs", params={"limit": 1})).json()

    assert [r["id"] for r in listed] == ids[::-1]
    assert [r["id"] for r in limited] == ids[-1:]


async def test_runs_belong_to_their_project_and_filter_by_target(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, display_name="crm")
    await client.post("/api/v1/projects", json={"display_name": "other"})
    run = await queue(client)

    assert [r["id"] for r in (await client.get(RUNS)).json()] == [run["id"]]
    assert [r["id"] for r in (await client.get(RUNS, params={"target_id": "@shop"})).json()] == [
        run["id"]
    ]
    assert (await client.get(RUNS, params={"target_id": "@crm"})).json() == []
    assert (await client.get(f"/api/v1/projects/@other/runs/{run['id']}")).status_code == 404
    assert (
        await client.post(f"/api/v1/projects/@other/runs/{run['id']}/cancel")
    ).status_code == 404
    assert (await client.get(f"/api/v1/projects/@other/runs/{run['id']}/logs")).status_code == 404
    assert (await client.get(f"{RUNS}/{uuid.uuid4()}")).status_code == 404
