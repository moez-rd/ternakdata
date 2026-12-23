"""The endpoints of grants. Who may call them, and what a grant opens, is tested in
test_access."""

import logging
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, grant_object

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
    return {
        "receiver": {"kind": "all_people"},
        "object": grant_object(catalog),
        "access": "read",
    }


async def add_person(client: httpx.AsyncClient, email: str = "max@example.com") -> dict[str, str]:
    """A member of the project, as the receiver of a grant."""
    added = await client.post(f"{PROJECT}/members", json={"email": email})
    assert added.status_code == 201, added.text
    return {"kind": "person", "user_id": added.json()["user_id"]}


async def add_account(
    client: httpx.AsyncClient, name: str = "etl", project: str = PROJECT
) -> dict[str, str]:
    """A service account, as the receiver of a grant."""
    added = await client.post(f"{project}/service-accounts", json={"name": name})
    assert added.status_code == 201, added.text
    return {"kind": "service_account", "id": added.json()["id"]}


async def test_a_new_catalog_is_open_unless_the_request_says_not_to(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await add_catalog(client, "prod")
    await add_catalog(client, "payroll", all_people_read=False)

    (grant,) = (await client.get(GRANTS)).json()

    assert grant.keys() == {
        "id",
        "receiver",
        "object",
        "access",
        "state",
        "given_by",
        "given_at",
    }
    assert grant["state"] == "applied"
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


async def test_the_log_names_the_receiver(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="control_plane.grants")
    await add_catalog(client, all_people_read=False)

    for receiver in (await add_person(client), await add_account(client)):
        for access in ("read", "write"):
            body = read_for_all() | {"receiver": receiver, "access": access}
            given = await client.put(GRANTS, json=body)
        await client.delete(f"{GRANTS}/{given.json()['id']}")

    logged = [record.getMessage() for record in caplog.records]
    for name, lines in (("max@example.com", logged[:3]), ("service account etl", logged[3:])):
        assert [line.partition(" (")[0] for line in lines] == [
            f"local gave {name} read on catalog prod",
            f"local gave {name} write on catalog prod",
            "local took write on catalog prod",
        ]
        assert lines[-1].endswith(f" from {name}")


async def test_a_person_and_a_service_account_can_be_given_access(
    client: httpx.AsyncClient,
) -> None:
    await add_catalog(client, all_people_read=False)
    person, account = await add_person(client), await add_account(client)

    given = [
        (await client.put(GRANTS, json=read_for_all() | {"receiver": receiver, "access": access}))
        for receiver, access in ((person, "write"), (account, "read"))
    ]

    assert [answer.status_code for answer in given] == [200, 200], given[0].text
    listed = (await client.get(GRANTS)).json()
    assert listed == [answer.json() for answer in given]
    assert [(grant["receiver"], grant["access"]) for grant in listed] == [
        (person | {"email": "max@example.com", "display_name": None}, "write"),
        (account | {"name": "etl"}, "read"),
    ]


async def test_another_access_changes_the_grant(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await add_catalog(client, all_people_read=False)
    receiver = await add_account(client)
    body = read_for_all() | {"receiver": receiver}

    read = (await client.put(GRANTS, json=body)).json()
    # A test is one transaction, with one now().
    await session.execute(update(Grant).values(given_at=Grant.given_at - timedelta(days=1)))
    written = (await client.put(GRANTS, json=body | {"access": "write"})).json()
    again = (await client.put(GRANTS, json=body | {"access": "write"})).json()

    assert written == read | {"access": "write"}
    # When it got the access it has now: not a day ago.
    assert written["given_at"] == read["given_at"]
    assert again == written
    assert (await client.get(GRANTS)).json() == [written]


async def test_a_changed_grant_keeps_its_place(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await add_catalog(client)
    body = read_for_all() | {"receiver": await add_account(client)}
    given = (await client.put(GRANTS, json=body)).json()
    before = [grant["id"] for grant in (await client.get(GRANTS)).json()]
    # A test is one transaction, with one now().
    await session.execute(update(Grant).values(given_at=Grant.given_at + timedelta(days=1)))
    await client.put(GRANTS, json=body | {"access": "write"})

    assert [grant["id"] for grant in (await client.get(GRANTS)).json()] == before
    assert before[-1] == given["id"]


async def test_a_receiver_is_in_the_project(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"display_name": "finance"})
    await add_catalog(client, all_people_read=False)
    outsider = await client.post("/api/v1/users", json={"email": "nina@example.com"})
    theirs = await add_account(client, project="/api/v1/projects/@finance")
    await add_account(client)
    members = (await client.get(f"{PROJECT}/members")).json()
    (etl,) = (m["user_id"] for m in members if m["service_account"])

    for receiver in (
        {"kind": "person", "user_id": outsider.json()["id"]},
        {"kind": "person", "user_id": str(uuid.uuid7())},
        # A service account is no person.
        {"kind": "person", "user_id": etl},
        theirs,
        {"kind": "service_account", "id": "0123456789ab"},
    ):
        refused = await client.put(GRANTS, json=read_for_all() | {"receiver": receiver})
        assert refused.status_code == 404, refused.text
    assert (await client.get(GRANTS)).json() == []


async def test_the_database_refuses_any_other_receiver_and_a_second_grant(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await client.post("/api/v1/projects", json={"display_name": "finance"})
    await add_catalog(client)
    await client.post("/api/v1/users", json={"email": "nina@example.com"})
    await add_account(client, "other", project="/api/v1/projects/@finance")
    await client.put(GRANTS, json=read_for_all() | {"receiver": await add_account(client)})
    catalog = (await session.scalars(select(Catalog))).one()
    ids = {user.email or user.name: user.id for user in await session.scalars(select(User))}

    for all_people, user_id in (
        (False, ids["nina@example.com"]),
        (False, ids["other"]),
        # Exactly one receiver.
        (False, None),
        (True, ids["etl"]),
        # Each has a grant already.
        (True, None),
        (False, ids["etl"]),
    ):
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    Grant(
                        project_id=catalog.project_id,
                        catalog_id=catalog.id,
                        all_people=all_people,
                        user_id=user_id,
                        access=Access.READ,
                    )
                )


async def test_a_disabled_service_account_keeps_its_grants(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await add_catalog(client)
    receiver = await add_account(client)
    await client.put(GRANTS, json=read_for_all() | {"receiver": receiver, "access": "write"})
    before = (await client.get(GRANTS)).json(), dict(catalog_server.subject_access)

    for enabled in (False, True):
        account = f"{PROJECT}/service-accounts/{receiver['id']}"
        assert (await client.patch(account, json={"enabled": enabled})).status_code == 200
        assert ((await client.get(GRANTS)).json(), catalog_server.subject_access) == before


@pytest.mark.parametrize("leaving", ["project", "ternakdata", "service account"])
async def test_grants_go_with_who_leaves(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, leaving: str
) -> None:
    await add_catalog(client)
    person, account = await add_person(client), await add_account(client)
    for receiver in (person, account):
        body = read_for_all() | {"receiver": receiver, "access": "write"}
        assert (await client.put(GRANTS, json=body)).status_code == 200
    assert len(catalog_server.subject_access) == 4
    path, stays = {
        "project": (f"{PROJECT}/members/{person['user_id']}", "service_account"),
        "ternakdata": (f"/api/v1/users/{person['user_id']}", "service_account"),
        "service account": (f"{PROJECT}/service-accounts/{account['id']}", "person"),
    }[leaving]

    catalog_server.fail = True
    refused = await client.delete(path)
    catalog_server.fail = False
    assert refused.status_code == 502, refused.text
    assert len((await client.get(GRANTS)).json()) == 3
    assert (await client.delete(path)).status_code == 204

    left = [grant["receiver"]["kind"] for grant in (await client.get(GRANTS)).json()]
    assert left == ["all_people", stays]
    kinds = {subject.is_service_account for _, subject in catalog_server.subject_access}
    assert kinds == {stays == "service_account"}


@pytest.mark.parametrize(
    "change",
    [
        # Not yet: groups.
        {"receiver": {"kind": "group", "id": "0123456789ab"}},
        {"receiver": {"kind": "service_account"}},
        {"receiver": {"kind": "person", "id": "0123456789ab"}},
        {"receiver": {"kind": "all_people", "id": "0123456789ab"}},
        {"object": {"catalog": "Not a name"}},
        # All people read at most.
        {"access": "write"},
        {"access": "admin"},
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
