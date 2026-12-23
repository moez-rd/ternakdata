"""Python ingestions: a dlt source from a published workspace file, with a connection of any
kind or none."""

from typing import Any

import httpx
import pytest

from tests.conftest import FakeOrchestrator, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
INGESTIONS = f"{PROJECT}/ingestions"
EVENTS = f"{INGESTIONS}/@events"
SOURCE = {
    "kind": "python",
    "workspace_id": "@Shared",
    "folder": "ingest",
    "main": "events.py",
    "function": "events",
}
CODE = "import dlt\n\ndef events(settings, secret):\n    return dlt.resource([], name='e')\n"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab, custom connection api, and ingest/events.py in the
    shared workspace."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await give(client, "etl", "write", "lab")
    response = await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "api",
            "kind": "custom",
            "settings": {"values": [{"name": "base_url", "value": "https://api.example.com"}]},
            "secret": "api-key-1",
        },
    )
    assert response.status_code == 201, response.text
    await client.post(
        f"{PROJECT}/workspaces/@Shared/files",
        json={"path": "ingest/events.py", "content": CODE},
    )


async def create(client: httpx.AsyncClient, **change: Any) -> httpx.Response:
    return await client.post(
        INGESTIONS,
        json={
            "display_name": "events",
            "connection_id": "@api",
            "catalog": "lab",
            "namespace": "events_raw",
            "run_as_id": "@etl",
            "source": SOURCE,
        }
        | change,
    )


async def test_a_python_ingestion_takes_any_connection_or_none(
    client: httpx.AsyncClient,
) -> None:
    created = await create(client)
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["connection"]["display_name"] == "api"
    assert (body["tables"], body["published_version"]) == ([], None)
    assert body["source"]["kind"] == "python"

    response = await client.patch(EVENTS, json={"connection_id": None})
    assert response.status_code == 200, response.text
    assert response.json()["connection"] is None


async def test_a_custom_connection_cannot_be_tested(client: httpx.AsyncClient) -> None:
    response = await client.post(f"{PROJECT}/connections/@api/test")

    assert response.status_code == 400
    assert "lacks the check capability" in response.json()["detail"]


async def test_the_main_file_is_a_python_file_of_the_folder(client: httpx.AsyncClient) -> None:
    for source, problem in (
        (SOURCE | {"main": "events.ipynb"}, "main"),
        (SOURCE | {"main": "../events.py"}, "main"),
    ):
        response = await create(client, source=source)
        assert response.status_code == 422, (source, response.text)
        assert problem in response.text


async def test_a_run_needs_a_published_version(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    refused = await client.post(f"{EVENTS}/runs")
    assert refused.status_code == 400, refused.text
    assert "has no published version" in refused.json()["detail"]

    published = await client.post(f"{EVENTS}/versions")
    assert published.status_code == 201, published.text
    assert [v["number"] for v in (await client.get(f"{EVENTS}/versions")).json()] == [1]
    assert (await client.get(EVENTS)).json()["published_version"] == 1
    detail = (await client.get(f"{EVENTS}/versions/1")).json()
    assert [f["path"] for f in detail["files"]] == ["events.py"]
    assert (await client.get(f"{EVENTS}/changes")).json()["changed"] == []


async def test_the_runner_gets_the_code_and_the_connection(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await client.post(f"{EVENTS}/versions")
    queued = await client.post(f"{EVENTS}/runs", json={"full_refresh": True})
    assert queued.status_code == 202, queued.text

    body = await orchestrator.claimed_spec(queued.json()["id"])
    spec = body["spec"]

    assert (body["runner"], body["internet"]) == ("dlt", "run")
    assert spec["kind"] == "python"
    assert spec["code"] == {"version": 1, "files": {"events.py": CODE}}
    assert spec["connection"] == {
        "kind": "custom",
        "settings": {"base_url": "https://api.example.com"},
    }
    assert spec["secret"] == "api-key-1"
    assert spec["full_refresh"] is True
    run = (await client.get(f"{PROJECT}/runs/{queued.json()['id']}")).json()
    assert run["code_version"] == 1


async def test_a_python_ingestion_takes_no_tables(client: httpx.AsyncClient) -> None:
    await create(client)
    await client.post(f"{EVENTS}/versions")

    response = await client.post(f"{EVENTS}/runs", json={"tables": ["e"]})

    assert response.status_code == 400
    assert "it takes no tables" in response.json()["detail"]
