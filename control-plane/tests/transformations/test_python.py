from typing import Any

import httpx
import pytest

from control_plane.runs.models import RunStatus
from tests.conftest import FakeCatalogServer, FakeOrchestrator, give

pytestmark = pytest.mark.anyio

TRANSFORMATIONS = "/api/v1/projects/@sales/transformations"
DAILY: dict[str, Any] = {
    "display_name": "daily",
    "kind": "python",
    "settings": {
        "main": "jobs/daily.py",
        "parameters": [
            {"name": "day", "type": "date"},
            {"name": "limit", "type": "integer", "default": "100"},
            {"name": "ratio", "type": "number", "default": "0.5"},
            {"name": "dry_run", "type": "boolean", "default": "false"},
            {"name": "label", "default": "nightly"},
        ],
    },
    "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
    "catalog": "lab",
    "namespace": "analytics",
    "run_as_id": "@etl",
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs lab, raw and mart (active) and broken (failed)."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    for name in ("raw", "lab", "mart"):
        await client.post(
            "/api/v1/projects/@sales/catalogs", json={"display_name": name, "sql_name": name}
        )
    await give(client, "etl", "write", "raw", "lab", "mart")
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "broken", "sql_name": "broken"}
    )
    catalog_server.fail = False


def settings(**change: Any) -> dict[str, Any]:
    return {"settings": DAILY["settings"] | change}


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(TRANSFORMATIONS, json=DAILY | change)
    assert response.status_code == 201, response.text
    return response.json()


async def test_a_python_transformation_runs_main_py_unless_told(
    client: httpx.AsyncClient,
) -> None:
    created = await create(client, settings={})

    assert created["settings"] == {"main": "main.py", "parameters": []}


@pytest.mark.parametrize(
    "change",
    [
        settings(main="jobs/daily.sql"),
        settings(main="../daily.py"),
        settings(main="jobs\\daily.py"),
        settings(reads=["raw"]),
        settings(parameters=[{"name": "Day", "type": "date"}]),
        settings(parameters=[{"name": "day"}, {"name": "day"}]),
        settings(parameters=[{"name": "day", "type": "date", "default": "31-12-2026"}]),
        settings(parameters=[{"name": "limit", "type": "integer", "default": "1.5"}]),
        settings(parameters=[{"name": "day", "type": "datetime"}]),
    ],
)
async def test_settings_are_checked(client: httpx.AsyncClient, change: dict[str, Any]) -> None:
    assert (await client.post(TRANSFORMATIONS, json=DAILY | change)).status_code == 422


async def test_a_run_has_every_active_catalog_of_the_project(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    queued = await client.post(
        f"{TRANSFORMATIONS}/@daily/runs", json={"parameters": {"day": "2026-12-19"}}
    )

    spark = (await orchestrator.claimed_spec(queued.json()["id"]))["spec"]["spark"]

    assert [catalog["name"] for catalog in spark["catalogs"]] == ["lab", "mart", "raw"]


async def test_a_workspace_main_file_is_the_one_its_settings_name(
    client: httpx.AsyncClient,
) -> None:
    code = {"kind": "workspace", "workspace_id": "@Shared", "folder": "jobs", "main": "other.py"}

    response = await client.post(TRANSFORMATIONS, json=DAILY | {"code": code, **settings()})

    assert (response.status_code, response.json()["detail"]) == (
        400,
        "The main file of this Python transformation is jobs/daily.py",
    )
    await create(client, code=code | {"main": "daily.py"}, **settings(main="daily.py"))


async def test_a_run_of_git_code_runs_the_file_of_the_settings_when_it_starts(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    async def pick(main: str) -> None:
        change = {"settings": {"main": main}}
        assert (await client.patch(f"{TRANSFORMATIONS}/@daily", json=change)).status_code == 200

    await create(client, settings={"main": "first.py"})
    run = (await client.post(f"{TRANSFORMATIONS}/@daily/runs", json={})).json()
    await pick("second.py")
    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]
    await pick("third.py")
    # Asked again, as an orchestrator that lost the answer does.
    again = (await orchestrator.spec(run["id"])).json()["spec"]
    read = (await client.get(f"/api/v1/projects/@sales/runs/{run['id']}")).json()

    assert (spec["main"], again["main"], read["main_file"]) == ("second.py",) * 3


async def test_a_run_gets_every_parameter_typed(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    queued = await client.post(
        f"{TRANSFORMATIONS}/@daily/runs",
        json={"parameters": {"day": "2026-12-19", "limit": 7, "ratio": 2}},
    )
    spec = (await orchestrator.claimed_spec(queued.json()["id"]))["spec"]

    assert queued.status_code == 202, queued.text
    assert queued.json()["parameters"] == {
        "parameters": {
            "day": "2026-12-19",
            "limit": 7,
            "ratio": 2,
            "dry_run": False,
            "label": "nightly",
        }
    }
    assert spec["main"] == "jobs/daily.py"
    assert spec["parameters"] == [
        {"name": "day", "type": "date", "value": "2026-12-19"},
        {"name": "limit", "type": "integer", "value": 7},
        {"name": "ratio", "type": "number", "value": 2},
        {"name": "dry_run", "type": "boolean", "value": False},
        {"name": "label", "type": "string", "value": "nightly"},
    ]


@pytest.mark.parametrize(
    ("parameters", "problem"),
    [
        ({}, "day: a value is needed: it has no default"),
        ({"day": "2026-12-19", "month": 12}, "no parameter named month"),
        ({"day": "2026-13-01"}, "day: expected a date, as in 2026-12-31"),
        ({"day": "2026-12-19", "limit": "7"}, "limit: expected a whole number"),
        ({"day": "2026-12-19", "limit": 7.5}, "limit: expected a whole number"),
        ({"day": "2026-12-19", "ratio": True}, "ratio: expected a number, as in 12.5"),
        ({"day": "2026-12-19", "dry_run": 1}, "dry_run: expected true or false"),
    ],
)
async def test_run_parameters_are_checked_against_the_settings(
    client: httpx.AsyncClient, parameters: dict[str, Any], problem: str
) -> None:
    await create(client)

    response = await client.post(f"{TRANSFORMATIONS}/@daily/runs", json={"parameters": parameters})

    assert (response.status_code, response.json()["detail"]) == (
        400,
        f"Not valid parameters for Transformation 'daily': {problem}",
    )


async def test_a_dbt_run_request_is_not_one_of_python(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.post(f"{TRANSFORMATIONS}/@daily/runs", json={"command": "run"})

    assert response.status_code == 400
    assert "command" in response.json()["detail"]


async def test_a_finished_run_reports_its_commit(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    queued = await client.post(
        f"{TRANSFORMATIONS}/@daily/runs", json={"parameters": {"day": "2026-12-19"}}
    )
    run_id = queued.json()["id"]
    await orchestrator.claim(run_id)
    await orchestrator.finish(
        run_id,
        RunStatus.FAILED,
        result={"commit": "abc"},
        error="daily.py failed: ValueError: no orders",
    )

    finished = (await client.get(f"/api/v1/projects/@sales/runs/{run_id}")).json()

    assert finished["result"] == {"commit": "abc", "nodes": []}
    assert finished["error"] == "daily.py failed: ValueError: no orders"
