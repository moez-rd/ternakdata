"""How a query gets its access to the catalogs: granted to who runs it at their first use,
just before their token. FakeQueryEngine refuses a subject that is not granted."""

from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI

from control_plane.catalogs.grants import ProjectGrants
from control_plane.runtime import Runtime
from tests.conftest import FakeCatalogServer, FakeQueryEngine

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalogs lab and prod."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    for name in ("lab", "prod"):
        await add_catalog(client, name)


async def add_catalog(client: httpx.AsyncClient, name: str) -> None:
    created = await client.post(
        f"{PROJECT}/catalogs", json={"display_name": name, "sql_name": name}
    )
    assert created.json()["status"] == "active", created.text


async def query(client: httpx.AsyncClient) -> httpx.Response:
    return await client.post(f"{PROJECT}/query", json={"sql": "SELECT 1"})


async def test_the_first_query_grants_every_catalog_and_later_ones_nothing(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    assert catalog_server.subject_grants == []

    for _ in range(3):
        assert (await query(client)).status_code == 200

    (subject,) = set(query_engine.subjects)
    assert sorted(catalog_server.subject_grants) == sorted(
        (catalog_id, subject) for catalog_id in catalog_server.catalogs
    )


async def test_a_new_catalog_is_granted_at_the_next_query(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    await query(client)
    await add_catalog(client, "dev")

    assert (await query(client)).status_code == 200

    assert [c.name for c in query_engine.runs[-1][0]] == ["dev", "lab", "prod"]
    assert len(catalog_server.subject_grants) == 3


async def test_the_first_query_after_a_restart_asks_the_catalog_server_again(
    app: FastAPI,
    client: httpx.AsyncClient,
    runtime: Runtime,
    catalog_server: FakeCatalogServer,
) -> None:
    await query(client)
    app.state.runtime = replace(runtime, grants=ProjectGrants(catalog_server))

    for _ in range(2):
        assert (await query(client)).status_code == 200

    assert len(catalog_server.subject_grants) == 4


async def test_no_query_runs_without_its_grant(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    catalog_server.fail = True
    refused = await query(client)
    catalog_server.fail = False

    assert (refused.status_code, refused.json()["detail"]) == (
        502,
        "Catalog server is unreachable",
    )
    assert query_engine.runs == []
    # Nothing is remembered as granted that was not.
    assert (await query(client)).status_code == 200


async def test_a_query_that_is_refused_grants_nothing(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    refused = await client.post(f"{PROJECT}/query", json={"sql": "SELECT * FROM other.s.t"})

    assert refused.status_code == 400
    assert catalog_server.subject_grants == []
