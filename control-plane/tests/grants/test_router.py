"""The endpoints of grants. Who may call them, and what a grant opens, is tested in
test_access."""

import logging

import httpx
import pytest

from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
GRANTS = f"{PROJECT}/grants"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"display_name": "sales"})


async def add_catalog(client: httpx.AsyncClient, name: str = "prod", **body: object) -> None:
    created = await client.post(
        f"{PROJECT}/catalogs", json={"display_name": name, "sql_name": name} | body
    )
    assert created.json()["status"] == "active", created.text


def read_for_all(catalog: str = "prod") -> dict[str, object]:
    return {"receiver": {"kind": "all_people"}, "object": {"catalog": catalog}, "access": "read"}


async def test_a_new_catalog_is_open_unless_the_request_says_not_to(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await add_catalog(client, "prod")
    await add_catalog(client, "payroll", all_people_read=False)

    (grant,) = (await client.get(GRANTS)).json()

    assert grant.keys() == {"id", "receiver", "object", "access", "given_by", "given_at"}
    assert {key: grant[key] for key in ("receiver", "object", "access")} == read_for_all()
    assert grant["given_by"] is None  # there is no login
    prod, payroll = catalog_server.catalogs
    names = {
        id_: {role.name for at, role in catalog_server.role_access if at == id_}
        for id_ in (prod, payroll)
    }
    # The owners read both.
    assert names == {prod: {"owners:read", "all-people:read"}, payroll: {"owners:read"}}


async def test_give_and_take(client: httpx.AsyncClient) -> None:
    await add_catalog(client, all_people_read=False)

    given = await client.put(GRANTS, json=read_for_all())
    again = await client.put(GRANTS, json=read_for_all())

    assert (given.status_code, again.status_code) == (200, 200), given.text
    assert given.json() == again.json()
    assert (await client.get(GRANTS)).json() == [given.json()]

    one = f"{GRANTS}/{given.json()['id']}"
    assert (await client.delete(one)).status_code == 204
    assert (await client.get(GRANTS)).json() == []
    assert (await client.delete(one)).status_code == 404


async def test_giving_and_taking_is_logged(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="control_plane.grants")

    await add_catalog(client)
    (grant,) = (await client.get(GRANTS)).json()
    await client.delete(f"{GRANTS}/{grant['id']}")
    await client.put(GRANTS, json=read_for_all())
    await client.put(GRANTS, json=read_for_all())  # changes nothing

    logged = [record.getMessage().partition(" (")[0] for record in caplog.records]
    assert logged == [
        "local gave all people read on catalog prod",
        "local took read on catalog prod",
        "local gave all people read on catalog prod",
    ]


@pytest.mark.parametrize(
    "change",
    [
        # Not yet: other receivers, objects and accesses.
        {"receiver": {"kind": "service_account"}},
        {"receiver": {"kind": "all_people", "id": "0123456789ab"}},
        {"object": {"catalog": "prod", "namespace": "bronze"}},
        {"object": {"catalog": "Not a name"}},
        {"access": "write"},
        {"state": "applied"},
    ],
)
async def test_an_invalid_grant_is_rejected(
    client: httpx.AsyncClient, change: dict[str, object]
) -> None:
    await add_catalog(client)

    assert (await client.put(GRANTS, json=read_for_all() | change)).status_code == 422


async def test_a_grant_is_on_a_catalog_of_the_project(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"display_name": "finance"})
    await add_catalog(client)
    (grant,) = (await client.get(GRANTS)).json()
    finance = "/api/v1/projects/@finance/grants"

    missing = await client.put(finance, json=read_for_all())

    assert missing.status_code == 404
    assert "Catalog 'prod' not found" in missing.json()["detail"]
    assert (await client.delete(f"{finance}/{grant['id']}")).status_code == 404
    assert (await client.get(GRANTS)).json() == [grant]


async def test_a_grant_goes_with_its_catalog(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await add_catalog(client, "prod")
    await add_catalog(client, "lab")

    deleted = await client.delete(f"{PROJECT}/catalogs/prod", params={"confirm_sql_name": "prod"})

    assert deleted.status_code == 204, deleted.text
    assert [g["object"]["catalog"] for g in (await client.get(GRANTS)).json()] == ["lab"]
    assert {catalog_id for catalog_id, _ in catalog_server.role_access} == set(
        catalog_server.catalogs
    )


async def test_nothing_changes_while_the_catalog_server_fails(
    client: httpx.AsyncClient,
    catalog_server: FakeCatalogServer,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await add_catalog(client, "prod")
    await add_catalog(client, "payroll", all_people_read=False)
    before = (await client.get(GRANTS)).json()
    caplog.set_level(logging.INFO, logger="control_plane.grants.service")
    caplog.clear()

    catalog_server.fail = True
    given = await client.put(GRANTS, json=read_for_all("payroll"))
    taken = await client.delete(f"{GRANTS}/{before[0]['id']}")
    catalog_server.fail = False

    for refused in (given, taken):
        assert (refused.status_code, refused.json()["detail"]) == (
            502,
            "Nothing was changed: Catalog server is unreachable",
        )
    assert (await client.get(GRANTS)).json() == before
    assert [r for r in caplog.records if r.name == "control_plane.grants.service"] == []


async def test_a_failed_catalog_keeps_its_choice_for_the_retry(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    for name, all_people_read in (("prod", True), ("payroll", False)):
        body = {"display_name": name, "sql_name": name, "all_people_read": all_people_read}
        created = await client.post(f"{PROJECT}/catalogs", json=body)
        assert created.json()["status"] == "failed", created.text
    # The grants of one that is not there yet can change too: the retry applies them.
    catalog_server.fail = False
    assert (await client.put(GRANTS, json=read_for_all("payroll"))).status_code == 200
    (prod,) = (g for g in (await client.get(GRANTS)).json() if g["object"]["catalog"] == "prod")
    assert (await client.delete(f"{GRANTS}/{prod['id']}")).status_code == 204
    assert catalog_server.role_access == {}

    for name in ("prod", "payroll"):
        retried = await client.post(f"{PROJECT}/catalogs/{name}/retry")
        assert retried.json()["status"] == "active", retried.text

    closed, opened = catalog_server.catalogs
    assert {(at, role.name) for at, role in catalog_server.role_access} == {
        (closed, "owners:read"),
        (opened, "owners:read"),
        (opened, "all-people:read"),
    }
