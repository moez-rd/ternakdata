"""How a query gets its access to the catalogs. A person has it through the roles of the
project; a service account is granted it at its first use, just before its token.
FakeQueryEngine reads the tables a query names as its subject."""

import uuid
from dataclasses import replace

import httpx
import pytest
from fastapi import FastAPI

from control_plane.catalogs.grants import ProjectGrants
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import (
    CatalogObjectNotFoundError,
    CatalogServerError,
    QueryCatalog,
    QueryFailedError,
)
from control_plane.runtime import Runtime
from tests.conftest import (
    AccessRefusedError,
    FakeCatalogServer,
    FakeQueryEngine,
    make_table,
)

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


@pytest.fixture
async def agent(client: httpx.AsyncClient) -> dict[str, str]:
    """The headers of a request of agent, a service account of project sales."""
    created = await client.post(f"{PROJECT}/service-accounts", json={"name": "agent"})
    tokens = f"{PROJECT}/service-accounts/{created.json()['id']}/tokens"
    token = (await client.post(tokens, json={"name": "laptop"})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def query(
    client: httpx.AsyncClient, headers: dict[str, str] | None = None, sql: str = "SELECT 1"
) -> httpx.Response:
    return await client.post(f"{PROJECT}/query", json={"sql": sql}, headers=headers)


async def test_a_persons_query_grants_nothing(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    prod = list(catalog_server.catalogs)[-1]
    catalog_server.add_table(prod, make_table())

    read = await query(client, sql="SELECT * FROM prod.bronze.orders")

    assert read.status_code == 200, read.text
    assert catalog_server.subject_grants == []


async def test_the_first_query_grants_every_catalog_and_later_ones_nothing(
    client: httpx.AsyncClient,
    agent: dict[str, str],
    catalog_server: FakeCatalogServer,
    query_engine: FakeQueryEngine,
) -> None:
    assert catalog_server.subject_grants == []

    for _ in range(3):
        assert (await query(client, agent)).status_code == 200

    (subject,) = set(query_engine.subjects)
    assert sorted(catalog_server.subject_grants) == sorted(
        (catalog_id, subject) for catalog_id in catalog_server.catalogs
    )


async def test_a_new_catalog_is_granted_at_the_next_query(
    client: httpx.AsyncClient,
    agent: dict[str, str],
    catalog_server: FakeCatalogServer,
    query_engine: FakeQueryEngine,
) -> None:
    await query(client, agent)
    await add_catalog(client, "dev")

    assert (await query(client, agent)).status_code == 200

    assert [c.name for c in query_engine.runs[-1][0]] == ["dev", "lab", "prod"]
    assert len(catalog_server.subject_grants) == 3


async def test_the_first_query_after_a_restart_asks_the_catalog_server_again(
    app: FastAPI,
    client: httpx.AsyncClient,
    agent: dict[str, str],
    runtime: Runtime,
    catalog_server: FakeCatalogServer,
) -> None:
    await query(client, agent)
    app.state.runtime = replace(runtime, grants=ProjectGrants(catalog_server))

    for _ in range(2):
        assert (await query(client, agent)).status_code == 200

    assert len(catalog_server.subject_grants) == 4


async def test_no_query_runs_without_its_grant(
    client: httpx.AsyncClient,
    agent: dict[str, str],
    catalog_server: FakeCatalogServer,
    query_engine: FakeQueryEngine,
) -> None:
    catalog_server.fail = True
    refused = await query(client, agent)
    catalog_server.fail = False

    assert (refused.status_code, refused.json()["detail"]) == (
        502,
        "Catalog server is unreachable",
    )
    assert query_engine.runs == []
    # Nothing is remembered as granted that was not.
    assert (await query(client, agent)).status_code == 200


async def test_a_query_that_is_refused_grants_nothing(
    client: httpx.AsyncClient, agent: dict[str, str], catalog_server: FakeCatalogServer
) -> None:
    refused = await query(client, agent, "SELECT * FROM other.s.t")

    assert refused.status_code == 400
    assert catalog_server.subject_grants == []


async def test_a_querys_subject_reads_and_changes_nothing(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    prod = list(catalog_server.catalogs)[-1]
    catalog_server.add_table(prod, make_table())

    read = await client.post(f"{PROJECT}/query", json={"sql": "SELECT * FROM prod.bronze.orders"})

    assert read.status_code == 200, read.text
    reader = catalog_server.signed_in(query_engine.subjects[-1])
    for change in (
        lambda: reader.write(prod, ("bronze",), "orders"),
        lambda: reader.drop(prod, ("bronze",), "orders"),
        lambda: reader.create_table(prod, make_table(name="copy")),
        lambda: reader.create_view(prod, ("bronze",), "copy"),
        lambda: reader.create_namespace(prod, ("silver",)),
    ):
        with pytest.raises(AccessRefusedError):
            change()
    # Missing, not refused: it may see that it is not there.
    with pytest.raises(CatalogObjectNotFoundError):
        reader.write(prod, ("bronze",), "missing")


async def test_a_subject_without_a_grant_finds_nothing(
    catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    prod = list(catalog_server.catalogs)[-1]
    catalog_server.add_table(prod, make_table())
    project_id = uuid.uuid7()
    stranger = ProjectSubject(project_id, uuid.uuid7(), Access.READ)
    signed_in = catalog_server.signed_in(stranger)

    for call in (
        lambda: signed_in.read(prod, ("bronze",), "orders"),
        lambda: signed_in.write(prod, ("bronze",), "orders"),
        lambda: signed_in.create_table(prod, make_table(name="copy")),
        lambda: signed_in.create_namespace(prod, ("silver",)),
    ):
        with pytest.raises(CatalogObjectNotFoundError):
            call()
    catalogs = [QueryCatalog("prod", project_id, prod)]
    with pytest.raises(QueryFailedError, match="prod.bronze.orders: .* does not exist"):
        await query_engine.run(stranger, catalogs, "SELECT * FROM prod.bronze.orders", 10)


async def test_a_query_on_a_missing_table_or_catalog_server_fails(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    prod = list(catalog_server.catalogs)[-1]
    catalog_server.add_table(prod, make_table())
    sql = "WITH o AS (SELECT * FROM prod.bronze.{}) SELECT * FROM o"

    found = await client.post(f"{PROJECT}/query", json={"sql": sql.format("orders")})
    missing = await client.post(f"{PROJECT}/query", json={"sql": sql.format("missing")})
    # Only the engine asks the catalog server.
    catalog_server.fail = True
    unavailable = await client.post(f"{PROJECT}/query", json={"sql": sql.format("orders")})

    assert found.status_code == 200, found.text
    assert (missing.status_code, unavailable.status_code) == (400, 400)
    assert "missing does not exist" in missing.json()["detail"]
    assert "unreachable" in unavailable.json()["detail"]
    with pytest.raises(CatalogServerError):
        catalog_server.signed_in(query_engine.subjects[-1]).read(prod, ("bronze",), "orders")
