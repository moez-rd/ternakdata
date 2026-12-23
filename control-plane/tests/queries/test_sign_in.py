"""What a query reaches on the catalogs: what the grants give the person or service account
that runs it. FakeQueryEngine reads the tables a query names as its subject."""

import uuid
from contextlib import nullcontext

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.grants.full_check import check_everything
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import (
    CatalogObjectNotFoundError,
    CatalogServerError,
    QueryCatalog,
    QueryFailedError,
)
from tests.conftest import (
    AccessRefusedError,
    FakeCatalogServer,
    FakeQueryEngine,
    give,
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


ORDERS = "SELECT * FROM {}.bronze.orders"


@pytest.fixture
def orders(catalog_server: FakeCatalogServer, sales: None) -> None:
    """A table bronze.orders in both catalogs."""
    for catalog_id in catalog_server.catalogs:
        catalog_server.add_table(catalog_id, make_table())


@pytest.mark.usefixtures("orders")
async def test_a_service_account_reads_only_what_it_is_given(
    client: httpx.AsyncClient, agent: dict[str, str]
) -> None:
    async def reads() -> set[str]:
        """The catalogs it reads."""
        found = set()
        for catalog in ("lab", "prod"):
            answer = await query(client, agent, ORDERS.format(catalog))
            if answer.status_code == 200:
                found.add(catalog)
            else:
                assert answer.json()["detail"] == (
                    f"Table {catalog}.bronze.orders not found, or you have no access"
                )
        return found

    # All people read both, and it is no person.
    assert await reads() == set()
    await give(client, "agent", "read", "prod")
    assert await reads() == {"prod"}
    await give(client, "agent", "write", "lab")
    assert await reads() == {"lab", "prod"}


@pytest.mark.usefixtures("orders")
async def test_taking_a_grant_away_works_for_a_token_issued_before(
    client: httpx.AsyncClient,
    agent: dict[str, str],
    catalog_server: FakeCatalogServer,
    query_engine: FakeQueryEngine,
) -> None:
    await give(client, "agent", "read", "prod")
    assert (await query(client, agent, ORDERS.format("prod"))).status_code == 200
    token = catalog_server.signed_in(query_engine.subjects[-1])
    prod = list(catalog_server.catalogs)[-1]
    token.read(prod, ("bronze",), "orders")

    grants = (await client.get(f"{PROJECT}/grants")).json()
    (grant,) = (g for g in grants if g["receiver"]["kind"] == "service_account")
    assert (await client.delete(f"{PROJECT}/grants/{grant['id']}")).status_code == 204

    with pytest.raises(CatalogObjectNotFoundError):
        token.read(prod, ("bronze",), "orders")
    assert (await query(client, agent, ORDERS.format("prod"))).status_code == 400


@pytest.mark.usefixtures("orders")
async def test_queries_and_a_restart_change_no_access(
    client: httpx.AsyncClient,
    agent: dict[str, str],
    catalog_server: FakeCatalogServer,
    session: AsyncSession,
) -> None:
    await give(client, "agent", "read", "prod")

    def access() -> tuple[object, ...]:
        server = catalog_server
        return dict(server.subject_access), dict(server.role_access), dict(server.role_members)

    before = access()

    for headers in (None, agent):
        for catalog in ("lab", "prod"):
            await query(client, headers, ORDERS.format(catalog))
    assert access() == before
    await check_everything(lambda: nullcontext(session), catalog_server, login_enabled=False)
    assert access() == before


@pytest.mark.usefixtures("orders")
async def test_a_person_who_may_write_still_only_reads_in_a_query(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    member = await client.post(f"{PROJECT}/members", json={"email": "max@example.com"})
    user_id = member.json()["user_id"]
    given = await client.put(
        f"{PROJECT}/grants",
        json={
            "receiver": {"kind": "person", "user_id": user_id},
            "object": {"catalog": "prod"},
            "access": "write",
        },
    )
    assert given.status_code == 200, given.text

    prod = list(catalog_server.catalogs)[-1]
    held = {
        subject.access: access
        for (catalog_id, subject), access in catalog_server.subject_access.items()
        if (catalog_id, subject.user_id) == (prod, uuid.UUID(user_id))
    }
    # Queries sign in as the one that reads. The other one is for later: no token names it.
    assert held == {Access.READ: Access.READ, Access.WRITE: Access.WRITE}
    changed = await query(client, sql="DROP TABLE prod.bronze.orders")
    assert changed.status_code == 400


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
    with pytest.raises(QueryFailedError, match="Catalog prod not found, or you have no access"):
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
    assert missing.json()["detail"] == (
        "Table prod.bronze.missing not found, or you have no access"
    )
    assert "unreachable" in unavailable.json()["detail"]
    with pytest.raises(CatalogServerError):
        catalog_server.signed_in(query_engine.subjects[-1]).read(prod, ("bronze",), "orders")
