"""The service account query endpoints run as."""

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.projects.models import Project
from control_plane.sharing.models import QueryEndpoint
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, give, make_table

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
ENDPOINTS = f"{PROJECT}/endpoints"
ORDERS = {"display_name": "orders", "sql": "SELECT * FROM lab.shop.orders"}


@pytest.fixture(autouse=True)
async def accounts(client: httpx.AsyncClient) -> dict[str, str]:
    """Projects sales, with catalog lab and service accounts reader and nightly, and finance,
    with other. The accounts' ids, by name."""
    ids = {}
    for project, names in {"sales": ["reader", "nightly"], "finance": ["other"]}.items():
        await client.post("/api/v1/projects", json={"display_name": project})
        for name in names:
            created = await client.post(
                f"/api/v1/projects/@{project}/service-accounts", json={"name": name}
            )
            ids[name] = created.json()["id"]
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    return ids


async def create(client: httpx.AsyncClient) -> str:
    """Creates endpoint orders, which runs as reader. Its path."""
    response = await client.post(ENDPOINTS, json=ORDERS | {"run_as_id": "@reader"})
    assert response.status_code == 201, response.text
    return f"{ENDPOINTS}/{response.json()['id']}"


async def test_an_endpoint_names_its_account(
    client: httpx.AsyncClient, accounts: dict[str, str]
) -> None:
    endpoint = await create(client)

    created = (await client.get(endpoint)).json()["run_as"]
    renamed = await client.patch(endpoint, json={"display_name": "all orders"})
    changed = await client.patch(endpoint, json={"run_as_id": "@nightly"})

    assert created == {"id": accounts["reader"], "name": "reader", "enabled": True}
    assert renamed.json()["run_as"] == created
    assert changed.json()["run_as"]["name"] == "nightly"
    [listed] = (await client.get(ENDPOINTS)).json()
    assert listed["run_as"]["name"] == "nightly"


async def test_it_needs_an_account_of_its_project(
    client: httpx.AsyncClient, accounts: dict[str, str]
) -> None:
    endpoint = await create(client)
    other = {"display_name": "other", "run_as_id": accounts["other"]}
    refused = {"detail": f"Project 'sales' has no service account '{accounts['other']}'"}

    without = await client.post(ENDPOINTS, json=ORDERS)
    created = await client.post(ENDPOINTS, json=ORDERS | other)
    changed = await client.patch(endpoint, json=other)

    assert without.status_code == 422
    assert (created.status_code, created.json()) == (400, refused)
    assert (changed.status_code, changed.json()) == (400, refused)


@pytest.mark.parametrize("name", [None, "other"])
async def test_the_database_refuses_any_other_account(
    client: httpx.AsyncClient, session: AsyncSession, name: str | None
) -> None:
    await create(client)
    account = await session.scalar(select(User.id).where(User.name == name)) if name else None

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(update(QueryEndpoint).values(run_as_id=account))


async def test_a_call_is_refused_with_a_disabled_account(
    client: httpx.AsyncClient, accounts: dict[str, str], catalog_server: FakeCatalogServer
) -> None:
    [lab] = catalog_server.catalogs
    catalog_server.add_table(lab, make_table(("shop",)))
    await give(client, "nightly", "read", "lab")
    endpoint = await create(client)
    account = f"{PROJECT}/service-accounts/{accounts['reader']}"
    await client.patch(account, json={"enabled": False})

    refused = await client.get(f"{endpoint}/data")
    await client.patch(endpoint, json={"run_as_id": "@nightly"})
    again = await client.get(f"{endpoint}/data")

    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Endpoint 'orders' runs as service account 'reader', which is disabled: an owner enables "
        "it or picks another one"
    )
    assert again.status_code == 200, again.text


async def test_a_call_reads_what_its_account_is_given(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    """Not what the caller may read."""
    [lab] = catalog_server.catalogs
    catalog_server.add_table(lab, make_table(("shop",)))
    endpoint = await create(client)

    refused = await client.get(f"{endpoint}/data")
    await give(client, "reader", "read", "lab")
    answered = await client.get(f"{endpoint}/data")

    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Endpoint 'orders' runs as service account 'reader': Table lab.shop.orders not found, or "
        "the account has no read access. An owner of the project can give it on the Access page"
    )
    assert answered.status_code == 200, answered.text


async def test_an_account_lists_its_endpoints_and_stays_while_it_has_any(
    client: httpx.AsyncClient, accounts: dict[str, str]
) -> None:
    endpoint = await create(client)
    account = f"{PROJECT}/service-accounts/{accounts['reader']}"

    detail = (await client.get(account)).json()
    refused = await client.delete(account)

    assert detail["endpoints"] == [{"id": endpoint.rsplit("/", 1)[1], "display_name": "orders"}]
    assert detail["targets"] == []
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Service account 'reader' cannot be deleted while these run as it: query endpoint "
        "'orders'. Pick another account for them first"
    )
    await client.patch(endpoint, json={"run_as_id": "@nightly"})
    assert (await client.get(account)).json()["endpoints"] == []
    assert (await client.delete(account)).status_code == 204


async def test_the_database_keeps_an_account_an_endpoint_runs_as(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client)
    reader = (await session.scalars(select(User).where(User.name == "reader"))).one()

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.delete(reader)


async def test_a_project_is_deleted_with_its_accounts_and_endpoints(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client)

    await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})
    project = await client.delete(PROJECT, params={"confirm_name": "sales"})

    assert project.status_code == 204, project.text
    assert (await session.scalars(select(QueryEndpoint.id))).all() == []
    assert (await session.scalars(select(Project.display_name))).all() == ["finance"]
    left = await session.scalars(select(User.name).where(User.project_id.is_not(None)))
    assert left.all() == ["other"]
