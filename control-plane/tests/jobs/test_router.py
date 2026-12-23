import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.jobs.models import JobTrigger
from control_plane.runs.models import Run
from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
JOBS = f"{PROJECT}/jobs"
NIGHTLY = {
    "display_name": "nightly",
    "target": {"kind": "ingestion", "id": "@shop"},
    "triggers": [{"kind": "schedule", "cron": "0 2 * * *", "timezone": "Asia/Jakarta"}],
}
MART = {
    "display_name": "mart",
    "target": {"kind": "transformation", "id": "@mart"},
    "triggers": [{"kind": "after", "target": {"kind": "ingestion", "id": "@shop"}}],
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalog lab, ingestion shop (tables orders and customers) and
    transformation mart."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )
    response = await client.post(
        f"{PROJECT}/ingestions",
        json={
            "display_name": "shop",
            "connection_id": "@shop",
            "catalog": "lab",
            "namespace": "shop_raw",
            "run_as_id": "@etl",
            "source": {
                "kind": "postgres",
                "tables": [
                    {"name": "orders", "mode": "replace"},
                    {"name": "customers", "mode": "replace"},
                ],
            },
        },
    )
    assert response.status_code == 201, response.text
    response = await client.post(
        f"{PROJECT}/transformations",
        json={
            "display_name": "mart",
            "kind": "dbt",
            "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
            "catalog": "lab",
            "namespace": "mart",
            "run_as_id": "@etl",
        },
    )
    assert response.status_code == 201, response.text


async def create(client: httpx.AsyncClient, job: dict[str, Any], **change: Any) -> dict[str, Any]:
    response = await client.post(JOBS, json=job | change)
    assert response.status_code == 201, response.text
    return response.json()


async def refused(client: httpx.AsyncClient, job: dict[str, Any]) -> tuple[int, Any]:
    response = await client.post(JOBS, json=job)
    return response.status_code, response.json()["detail"]


# --- Jobs -------------------------------------------------------------------------------


async def test_create(client: httpx.AsyncClient) -> None:
    job = await create(client, NIGHTLY, retries=2)
    shop = (await client.get(f"{PROJECT}/ingestions/@shop")).json()

    assert {k: v for k, v in job.items() if k not in ("id", "created_at", "updated_at")} == {
        "display_name": "nightly",
        "target": {"kind": "ingestion", "id": shop["id"], "display_name": "shop"},
        "script": None,
        "parameters": {"full_refresh": False},
        "retries": 2,
        "retry_delay_seconds": 60,
        "enabled": True,
        "triggers": [
            {
                "kind": "schedule",
                "cron": "0 2 * * *",
                "timezone": "Asia/Jakarta",
                "next_run_at": None,
                "target": None,
            }
        ],
    }


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await create(client, NIGHTLY)
    await create(client, MART)

    assert [j["display_name"] for j in (await client.get(JOBS)).json()] == ["mart", "nightly"]
    shop = (await client.get(f"{PROJECT}/ingestions/@shop")).json()
    assert (await client.get(f"{JOBS}/@mart")).json()["triggers"][0]["target"] == {
        "kind": "ingestion",
        "id": shop["id"],
        "display_name": "shop",
    }
    assert (await client.get(f"{JOBS}/@nope")).status_code == 404


@pytest.mark.parametrize(
    ("cron", "tidy"),
    [
        ("*/15 * * * *", "*/15 * * * *"),
        ("30  2 1,15 jan-jun mon-fri", "30 2 1,15 JAN-JUN MON-FRI"),
        ("0 0 * * 7", "0 0 * * 7"),
        ("0-30/5 8-18 * * *", "0-30/5 8-18 * * *"),
        ("@Daily", "@daily"),
    ],
)
async def test_schedules_are_tidied(client: httpx.AsyncClient, cron: str, tidy: str) -> None:
    trigger = {"kind": "schedule", "cron": cron}

    job = await create(client, NIGHTLY, triggers=[trigger])

    assert (job["triggers"][0]["cron"], job["triggers"][0]["timezone"]) == (tidy, "UTC")


@pytest.mark.parametrize(
    "trigger",
    [
        {"kind": "schedule", "cron": "* * * *"},
        {"kind": "schedule", "cron": "60 * * * *"},
        {"kind": "schedule", "cron": "* * 0 * *"},
        {"kind": "schedule", "cron": "* * * * 8"},
        {"kind": "schedule", "cron": "5/10 * * * *"},
        {"kind": "schedule", "cron": "*/0 * * * *"},
        {"kind": "schedule", "cron": "5-1 * * * *"},
        {"kind": "schedule", "cron": "0 0 L * *"},
        {"kind": "schedule", "cron": "0 0 * * MON#2"},
        {"kind": "schedule", "cron": "@reboot"},
        {"kind": "schedule", "cron": "0 0 * * *", "timezone": "Mars/Olympus"},
        {"kind": "after"},
        {"kind": "after", "target": {"kind": "unknown", "id": "@shop"}},
        {"kind": "never"},
    ],
)
async def test_invalid_triggers_are_rejected(client: httpx.AsyncClient, trigger: dict) -> None:
    assert (await client.post(JOBS, json=NIGHTLY | {"triggers": [trigger]})).status_code == 422


@pytest.mark.parametrize(
    "change",
    [
        {"target": None},
        {"target": {"kind": "maintenance", "id": "@mart"}},
        {"retries": 11},
        {"retry_delay_seconds": -1},
        {"slug": "nightly"},
    ],
)
async def test_invalid_fields_are_rejected(client: httpx.AsyncClient, change: dict) -> None:
    assert (await client.post(JOBS, json=NIGHTLY | change)).status_code == 422


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"target": {"kind": "ingestion", "id": "@crm"}},
            "Project 'sales' has no ingestion '000000000000'",
        ),
        (
            {"triggers": [{"kind": "after", "target": {"kind": "transformation", "id": "@crm"}}]},
            "Project 'sales' has no transformation '000000000000'",
        ),
        ({"parameters": {"tables": ["payments"]}}, "Ingestion 'shop' has no table payments"),
        (
            {"parameters": {"command": "run"}},
            "Not valid parameters for Ingestion 'shop': command: Extra inputs are not permitted",
        ),
        (
            {"triggers": [{"kind": "schedule", "cron": "@daily"}] * 2},
            "The job has the same trigger twice: schedule '@daily' in UTC",
        ),
    ],
)
async def test_refused(client: httpx.AsyncClient, change: dict, message: str) -> None:
    assert await refused(client, NIGHTLY | change) == (400, message)


async def test_transformation_parameters_are_checked_and_filled_in(
    client: httpx.AsyncClient,
) -> None:
    status, detail = await refused(
        client, MART | {"parameters": {"command": "test", "full_refresh": True}}
    )
    job = await create(client, MART, parameters={"command": "run", "select": ["tag:daily"]})

    assert status == 400
    assert "full_refresh does not apply to the test command" in detail
    assert job["parameters"] == {
        "command": "run",
        "select": ["tag:daily"],
        "exclude": [],
        "full_refresh": False,
    }


async def test_duplicate_name_is_a_conflict(client: httpx.AsyncClient) -> None:
    await create(client, NIGHTLY)

    assert (await client.post(JOBS, json=NIGHTLY)).status_code == 409


# --- After triggers that would loop -----------------------------------------------------


async def test_a_target_cannot_start_itself(client: httpx.AsyncClient) -> None:
    job = NIGHTLY | {
        "triggers": [{"kind": "after", "target": {"kind": "ingestion", "id": "@shop"}}]
    }

    assert await refused(client, job) == (
        400,
        "These triggers would start one another in a loop: Ingestion 'shop' → Ingestion 'shop'",
    )


async def test_triggers_cannot_loop(client: httpx.AsyncClient) -> None:
    await create(client, MART)
    job = NIGHTLY | {
        "triggers": [{"kind": "after", "target": {"kind": "transformation", "id": "@mart"}}]
    }

    assert await refused(client, job) == (
        400,
        "These triggers would start one another in a loop: "
        "Transformation 'mart' → Ingestion 'shop' → Transformation 'mart'",
    )


async def test_a_job_may_change_the_triggers_it_loops_with(client: httpx.AsyncClient) -> None:
    """The job's own current triggers do not count: they are being replaced."""
    await create(client, MART)

    response = await client.patch(
        f"{JOBS}/@mart", json={"triggers": [{"kind": "schedule", "cron": "@hourly"}]}
    )
    response_nightly = await client.post(
        JOBS,
        json=NIGHTLY
        | {"triggers": [{"kind": "after", "target": {"kind": "transformation", "id": "@mart"}}]},
    )

    assert response.status_code == 200, response.text
    assert response_nightly.status_code == 201, response_nightly.text


# --- Changing jobs ----------------------------------------------------------------------


async def set_next_run(session: AsyncSession, when: datetime) -> None:
    """As the orchestrator does for every schedule."""
    await session.execute(update(JobTrigger).values(next_run_at=when))
    await session.commit()


async def test_unchanged_schedules_keep_their_next_time(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client, NIGHTLY)
    when = datetime(2030, 1, 1, 19, tzinfo=UTC)
    await set_next_run(session, when)
    triggers = [*NIGHTLY["triggers"], {"kind": "schedule", "cron": "@hourly"}]

    job = (await client.patch(f"{JOBS}/@nightly", json={"triggers": triggers})).json()

    assert [(t["cron"], t["next_run_at"]) for t in job["triggers"]] == [
        ("0 2 * * *", "2030-01-01T19:00:00Z"),
        ("@hourly", None),
    ]


async def test_update(client: httpx.AsyncClient) -> None:
    await create(client, NIGHTLY)

    job = (
        await client.patch(
            f"{JOBS}/@nightly",
            json={"display_name": "Night", "parameters": {"tables": ["orders"]}, "retries": 3},
        )
    ).json()

    assert (job["display_name"], job["parameters"], job["retries"]) == (
        "Night",
        {"tables": ["orders"], "full_refresh": False},
        3,
    )
    assert job["triggers"][0]["cron"] == "0 2 * * *"


async def test_the_target_is_fixed(client: httpx.AsyncClient) -> None:
    await create(client, NIGHTLY)

    response = await client.patch(
        f"{JOBS}/@nightly", json={"target": {"kind": "ingestion", "id": "@other"}}
    )

    assert response.status_code == 422


async def test_disabling_cancels_waiting_runs_and_enabling_starts_schedules_over(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client, NIGHTLY)
    await set_next_run(session, datetime(2030, 1, 1, tzinfo=UTC))
    run = (await client.post(f"{JOBS}/@nightly/runs")).json()

    disabled = (await client.patch(f"{JOBS}/@nightly", json={"enabled": False})).json()
    await set_next_run(session, datetime(2030, 1, 1, tzinfo=UTC))
    enabled = (await client.patch(f"{JOBS}/@nightly", json={"enabled": True})).json()
    row = await session.get_one(JobTrigger, (await session.scalars(select(JobTrigger.id))).one())

    assert (await client.get(f"{PROJECT}/runs/{run['id']}")).json()["status"] == "cancelled"
    assert disabled["triggers"][0]["next_run_at"] is None
    assert enabled["triggers"][0]["next_run_at"] is None
    assert row.next_run_at is None


async def test_delete_cancels_waiting_runs_and_keeps_history(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client, NIGHTLY)
    run = (await client.post(f"{JOBS}/@nightly/runs")).json()

    response = await client.delete(f"{JOBS}/@nightly")
    kept = (await client.get(f"{PROJECT}/runs/{run['id']}")).json()

    assert response.status_code == 204
    assert (kept["status"], kept["job_id"]) == ("cancelled", None)
    assert (await client.get(f"{JOBS}/@nightly")).status_code == 404


# --- Running a job ----------------------------------------------------------------------


async def test_run_a_job_now(client: httpx.AsyncClient) -> None:
    job = await create(client, NIGHTLY, parameters={"tables": ["orders"]})

    run = (await client.post(f"{JOBS}/@nightly/runs")).json()
    again = await client.post(f"{JOBS}/@nightly/runs")
    runs = (await client.get(f"{JOBS}/@nightly/runs")).json()

    assert {
        k: run[k]
        for k in (
            "target",
            "status",
            "job_id",
            "cause",
            "cause_run_id",
            "attempt",
            "not_before",
            "parameters",
        )
    } == {
        "target": job["target"],
        "status": "queued",
        "job_id": job["id"],
        "cause": "manual",
        "cause_run_id": None,
        "attempt": 1,
        "not_before": None,
        "parameters": {"tables": ["orders"], "full_refresh": False},
    }
    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Ingestion 'shop' already has a run waiting",
    )
    assert [r["id"] for r in runs] == [run["id"]]


async def test_runs_of_the_target_itself_belong_to_no_job(client: httpx.AsyncClient) -> None:
    await create(client, NIGHTLY)

    run = (await client.post(f"{PROJECT}/ingestions/@shop/runs")).json()

    assert (run["job_id"], run["cause"], run["attempt"]) == (None, "manual", 1)
    assert (await client.get(f"{JOBS}/@nightly/runs")).json() == []


# --- Deleting targets -------------------------------------------------------------------


async def test_a_target_that_starts_jobs_cannot_be_deleted(client: httpx.AsyncClient) -> None:
    await create(client, MART)

    response = await client.delete(f"{PROJECT}/ingestions/@shop")

    assert (response.status_code, response.json()["detail"]) == (
        409,
        "Ingestion 'shop' starts jobs mart: remove their after triggers on it first",
    )


async def test_deleting_a_target_deletes_its_jobs(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client, NIGHTLY)
    await create(client, MART)
    run = (await client.post(f"{JOBS}/@mart/runs")).json()
    await client.post(f"{PROJECT}/runs/{run['id']}/cancel")

    response = await client.delete(f"{PROJECT}/transformations/@mart")

    assert response.status_code == 204, response.text
    assert [j["display_name"] for j in (await client.get(JOBS)).json()] == ["nightly"]
    assert await session.scalar(select(Run.id).where(Run.id == uuid.UUID(run["id"]))) is None
