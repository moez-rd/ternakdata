from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import nbformat
import pytest

from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.runs.models import RunStatus
from control_plane.runs.tokens import issue_query_token
from tests.conftest import FakeOrchestrator, FakeRunOutputStorage, give

pytestmark = pytest.mark.anyio

TRANSFORMATIONS = "/api/v1/projects/@sales/transformations"
RUNS = "/api/v1/projects/@sales/runs"
OUTPUT = "/run-outputs/v1/output"
DAILY: dict[str, Any] = {
    "display_name": "daily",
    "kind": "notebook",
    "settings": {
        "main": "jobs/daily.ipynb",
        "parameters": [{"name": "day", "type": "date", "default": "2026-12-19"}],
    },
    "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
    "catalog": "lab",
    "namespace": "analytics",
    "run_as_id": "@etl",
}


def executed(text: str = "42\n") -> bytes:
    cell = nbformat.v4.new_code_cell("print(42)", execution_count=1, id="printed")
    cell.outputs = [nbformat.v4.new_output("stream", name="stdout", text=text)]
    return nbformat.writes(nbformat.v4.new_notebook(cells=[cell])).encode()


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalogs lab and raw."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    for name in ("raw", "lab"):
        await client.post(
            "/api/v1/projects/@sales/catalogs", json={"display_name": name, "sql_name": name}
        )
    await give(client, "etl", "write", "raw", "lab")


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(TRANSFORMATIONS, json=DAILY | change)
    assert response.status_code == 201, response.text
    return response.json()


async def running(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, name: str = "daily"
) -> tuple[str, str]:
    """Starts a run of `name`: its id, and its run token."""
    queued = await client.post(f"{TRANSFORMATIONS}/@{name}/runs", json={})
    assert queued.status_code == 202, queued.text
    run_id = queued.json()["id"]
    spec = (await orchestrator.claimed_spec(run_id))["spec"]
    return run_id, spec["auth"]["token"]


def put(client: httpx.AsyncClient, token: str | None, body: bytes) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.put(OUTPUT, content=body, headers=headers)


async def test_a_notebook_runs_main_ipynb_unless_told(client: httpx.AsyncClient) -> None:
    created = await create(client, settings={})

    assert created["settings"]["main"] == "main.ipynb"


async def test_its_main_file_is_a_notebook(client: httpx.AsyncClient) -> None:
    response = await client.post(TRANSFORMATIONS, json=DAILY | {"settings": {"main": "a.py"}})

    assert response.status_code == 422


async def test_a_run_is_told_where_to_keep_its_output(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    queued = await client.post(f"{TRANSFORMATIONS}/@daily/runs", json={})

    body = await orchestrator.claimed_spec(queued.json()["id"])

    assert body["runner"] == "python"
    assert body["spec"]["main"] == "jobs/daily.ipynb"
    assert body["spec"]["output_uri"] == "http://control-plane.test/run-outputs/v1/output"
    assert body["spec"]["parameters"] == [{"name": "day", "type": "date", "value": "2026-12-19"}]
    assert sorted(c["name"] for c in body["spec"]["spark"]["catalogs"]) == ["lab", "raw"]


async def test_the_executed_notebook_is_kept_and_members_read_it(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, token = await running(client, orchestrator)

    kept = await put(client, token, executed())
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED, result={"commit": None})
    read = await client.get(f"{RUNS}/{run_id}/output")

    assert kept.status_code == 204, kept.text
    assert read.status_code == 200
    assert read.content == executed()
    assert read.headers["content-type"] == "application/x-ipynb+json"
    # Opened on its own, it is a file to save, and no page of the console's origin.
    assert read.headers["content-security-policy"] == "sandbox"
    assert read.headers["x-content-type-options"] == "nosniff"
    assert read.headers["content-disposition"] == (
        f'attachment; filename="daily-{run_id[-8:]}.ipynb"'
    )


async def test_a_run_may_replace_its_output_while_it_runs(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, token = await running(client, orchestrator)

    await put(client, token, executed("1\n"))
    await put(client, token, executed("2\n"))

    assert (await client.get(f"{RUNS}/{run_id}/output")).content == executed("2\n")


async def test_a_run_that_kept_nothing_has_no_output(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, _ = await running(client, orchestrator)

    response = await client.get(f"{RUNS}/{run_id}/output")

    assert (response.status_code, response.json()["detail"]) == (404, "The run kept no output")


async def test_a_runs_output_comes_from_its_own_token_only(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    """Of two runs of one service account in one catalog, neither writes the other's."""
    await create(client)
    await create(client, display_name="weekly")
    daily, daily_token = await running(client, orchestrator)
    weekly, weekly_token = await running(client, orchestrator, "weekly")

    await put(client, weekly_token, executed("weekly\n"))
    none_yet = await client.get(f"{RUNS}/{daily}/output")
    await put(client, daily_token, executed("daily\n"))

    assert none_yet.status_code == 404
    assert (await client.get(f"{RUNS}/{daily}/output")).content == executed("daily\n")
    assert (await client.get(f"{RUNS}/{weekly}/output")).content == executed("weekly\n")


async def test_an_output_needs_a_runs_token(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    issuer: Issuer,
    run_outputs: FakeRunOutputStorage,
) -> None:
    await create(client)
    await running(client, orchestrator)
    person = ProjectSubject(uuid4(), uuid4(), Access.READ)
    query = issue_query_token(issuer, person, timedelta(minutes=5)).value

    for token, detail in (
        (None, "Sign in with a run's token"),
        ("not-a-token", "The token is not valid or has expired"),
        (query, "Only a run's token keeps its output"),
    ):
        response = await put(client, token, executed())
        assert (response.status_code, response.json()["detail"]) == (401, detail)
    assert run_outputs.outputs == {}


async def test_a_run_keeps_no_output_once_its_account_is_disabled(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_outputs: FakeRunOutputStorage
) -> None:
    await create(client)
    _, token = await running(client, orchestrator)
    accounts = "/api/v1/projects/@sales/service-accounts"
    (etl,) = (await client.get(accounts)).json()
    disabled = await client.patch(f"{accounts}/{etl['id']}", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text

    response = await put(client, token, executed())

    assert (response.status_code, response.json()["detail"]) == (
        401,
        "The token's service account is disabled",
    )
    assert run_outputs.outputs == {}


async def test_a_run_that_ended_keeps_nothing_more(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, token = await running(client, orchestrator)
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)

    response = await put(client, token, executed())

    assert (response.status_code, response.json()["detail"]) == (
        401,
        f"Run {run_id} is not running",
    )


@pytest.mark.parametrize("body", [b"not json", b'{"cells": []}', "é".encode("latin-1")])
async def test_an_output_must_be_a_notebook(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, body: bytes
) -> None:
    await create(client)
    _, token = await running(client, orchestrator)

    response = await put(client, token, body)

    assert (response.status_code, response.json()["detail"]) == (
        400,
        "The output is not a notebook (nbformat 4)",
    )


async def test_an_output_has_a_size_limit(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("control_plane.runs.outputs_router.MAX_OUTPUT", 100)
    await create(client)
    _, token = await running(client, orchestrator)

    response = await put(client, token, executed())

    assert response.status_code == 413


async def test_runs_of_a_python_transformation_keep_no_output(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client, kind="python", settings={"main": "daily.py"})
    run_id, token = await running(client, orchestrator)

    kept = await put(client, token, executed())
    read = await client.get(f"{RUNS}/{run_id}/output")

    assert (kept.status_code, kept.json()["detail"]) == (403, f"Run {run_id} keeps no output")
    assert (read.status_code, read.json()["detail"]) == (
        404,
        "The run kept no output: only a run of a notebook does",
    )


async def test_an_output_stays_after_another_notebook_is_picked(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, token = await running(client, orchestrator)
    changed = await client.patch(
        f"{TRANSFORMATIONS}/@daily", json={"settings": {"main": "jobs/weekly.ipynb"}}
    )
    assert changed.status_code == 200, changed.text

    kept = await put(client, token, executed())

    assert kept.status_code == 204, kept.text
    assert (await client.get(f"{RUNS}/{run_id}/output")).content == executed()
    assert (await client.get(f"{RUNS}/{run_id}")).json()["main_file"] == "jobs/daily.ipynb"


async def test_outputs_go_with_their_transformation(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_outputs: FakeRunOutputStorage
) -> None:
    await create(client)
    await create(client, display_name="weekly")
    runs = {}
    for name in ("daily", "weekly"):
        runs[name], token = await running(client, orchestrator, name)
        await put(client, token, executed())
        await orchestrator.finish(runs[name], RunStatus.SUCCEEDED)

    deleted = await client.delete(f"{TRANSFORMATIONS}/@daily")

    assert deleted.status_code == 204
    assert [run for _, run in run_outputs.outputs] == [UUID(runs["weekly"])]


async def test_outputs_go_with_their_catalog(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_outputs: FakeRunOutputStorage
) -> None:
    await create(client)
    run_id, token = await running(client, orchestrator)
    await put(client, token, executed())
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)

    deleted = await client.delete(
        "/api/v1/projects/@sales/catalogs/lab", params={"confirm_sql_name": "lab"}
    )

    assert deleted.status_code == 204, deleted.text
    assert run_outputs.outputs == {}
