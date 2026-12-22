from typing import Any
from uuid import UUID

import httpx
import nbformat
import pytest

from control_plane.runs.models import RunStatus
from tests.conftest import FakeOrchestrator, FakeRunOutputStorage

pytestmark = pytest.mark.anyio

TRANSFORMATIONS = "/api/v1/projects/@sales/transformations"
RUNS = "/api/v1/projects/@sales/runs"
OUTPUT = "/run-outputs/v1/output"
DAILY: dict[str, Any] = {
    "display_name": "daily",
    "kind": "notebook",
    "settings": {
        "main": "jobs/daily.ipynb",
        "reads": ["raw"],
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


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(TRANSFORMATIONS, json=DAILY | change)
    assert response.status_code == 201, response.text
    return response.json()


async def running(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, name: str = "daily"
) -> tuple[str, dict[str, str]]:
    """Starts a run of `name`: its id, and its run tokens by catalog."""
    queued = await client.post(f"{TRANSFORMATIONS}/@{name}/runs", json={})
    assert queued.status_code == 202, queued.text
    run_id = queued.json()["id"]
    spec = (await orchestrator.claimed_spec(run_id))["spec"]
    return run_id, {c["name"]: c["auth"]["token"] for c in spec["spark"]["catalogs"]}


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
    run_id, tokens = await running(client, orchestrator)

    kept = await put(client, tokens["lab"], executed())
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
    run_id, tokens = await running(client, orchestrator)

    await put(client, tokens["lab"], executed("1\n"))
    await put(client, tokens["lab"], executed("2\n"))

    assert (await client.get(f"{RUNS}/{run_id}/output")).content == executed("2\n")


async def test_a_run_that_kept_nothing_has_no_output(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, _ = await running(client, orchestrator)

    response = await client.get(f"{RUNS}/{run_id}/output")

    assert (response.status_code, response.json()["detail"]) == (404, "The run kept no output")


@pytest.mark.parametrize(
    ("token", "status", "detail"),
    [
        (None, 401, "Sign in with a run's token"),
        ("raw", 403, "Only the token of the transformation's own catalog keeps the run's output"),
        ("not-a-token", 401, "The token is not valid or has expired"),
    ],
)
async def test_only_the_runs_own_catalog_token_keeps_its_output(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
    token: str | None,
    status: int,
    detail: str,
) -> None:
    await create(client)
    _, tokens = await running(client, orchestrator)

    response = await put(client, tokens.get(token or "", token), executed())

    assert (response.status_code, response.json()["detail"]) == (status, detail)
    assert run_outputs.outputs == {}


async def test_a_run_that_ended_keeps_nothing_more(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run_id, tokens = await running(client, orchestrator)
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)

    response = await put(client, tokens["lab"], executed())

    assert (response.status_code, response.json()["detail"]) == (
        401,
        f"Run {run_id} is not running",
    )


@pytest.mark.parametrize("body", [b"not json", b'{"cells": []}', "é".encode("latin-1")])
async def test_an_output_must_be_a_notebook(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, body: bytes
) -> None:
    await create(client)
    _, tokens = await running(client, orchestrator)

    response = await put(client, tokens["lab"], body)

    assert (response.status_code, response.json()["detail"]) == (
        400,
        "The output is not a notebook (nbformat 4)",
    )


async def test_an_output_has_a_size_limit(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("control_plane.runs.outputs_router.MAX_OUTPUT", 100)
    await create(client)
    _, tokens = await running(client, orchestrator)

    response = await put(client, tokens["lab"], executed())

    assert response.status_code == 413


async def test_runs_of_a_python_transformation_keep_no_output(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client, kind="python", settings={"main": "daily.py"})
    run_id, tokens = await running(client, orchestrator)

    kept = await put(client, tokens["lab"], executed())
    read = await client.get(f"{RUNS}/{run_id}/output")

    assert (kept.status_code, kept.json()["detail"]) == (403, f"Run {run_id} keeps no output")
    assert (read.status_code, read.json()["detail"]) == (
        404,
        "Runs of Transformation 'daily' keep no output",
    )


async def test_outputs_go_with_their_transformation(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_outputs: FakeRunOutputStorage
) -> None:
    await create(client)
    await create(client, display_name="weekly")
    runs = {}
    for name in ("daily", "weekly"):
        runs[name], tokens = await running(client, orchestrator, name)
        await put(client, tokens["lab"], executed())
        await orchestrator.finish(runs[name], RunStatus.SUCCEEDED)

    deleted = await client.delete(f"{TRANSFORMATIONS}/@daily")

    assert deleted.status_code == 204
    assert [run for _, run in run_outputs.outputs] == [UUID(runs["weekly"])]


async def test_outputs_go_with_their_catalog(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_outputs: FakeRunOutputStorage
) -> None:
    await create(client)
    run_id, tokens = await running(client, orchestrator)
    await put(client, tokens["lab"], executed())
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)

    deleted = await client.delete(
        "/api/v1/projects/@sales/catalogs/lab", params={"confirm_sql_name": "lab"}
    )

    assert deleted.status_code == 204, deleted.text
    assert run_outputs.outputs == {}
