"""Groups that owners make: who is in them, and what their grants open to each member."""

import logging
import uuid
from contextlib import nullcontext
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog
from control_plane.grants.full_check import check_everything
from control_plane.grants.models import Grant
from control_plane.groups.models import Group, GroupMember
from control_plane.issuer.subjects import Access, group_roles
from control_plane.users.models import User
from tests.conftest import apply_waiting, make_table
from tests.grants.conftest import GRANTS, GROUPS, PROJECT, Lab, allows

pytestmark = pytest.mark.anyio

OPS = ("ops",)
RAW = ("raw",)
FILES = "volume://lab/ops/files"


async def groups(lab: Lab) -> list[dict[str, Any]]:
    answer = await lab.client.get(GROUPS)
    assert answer.status_code == 200, answer.text
    return answer.json()


@pytest.fixture
async def etl(lab: Lab) -> dict[str, str]:
    """The headers of a request of service account etl."""
    tokens = f"{PROJECT}/service-accounts/{lab.receivers['service_account']['id']}/tokens"
    token = (await lab.client.post(tokens, json={"name": "laptop"})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def query(lab: Lab, headers: dict[str, str]) -> int:
    sql = {"sql": "SELECT * FROM lab.ops.orders"}
    return (await lab.client.post(f"{PROJECT}/query", json=sql, headers=headers)).status_code


# --- Groups and their members ---------------------------------------------------------------


async def test_a_group_is_made_renamed_and_deleted(
    lab: Lab, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="control_plane.groups")
    made = await lab.client.post(GROUPS, json={"display_name": " Analysts "})
    assert made.status_code == 201, made.text
    group = made.json()
    assert (group["display_name"], group["members"], group["grants"]) == ("Analysts", [], 0)
    one = f"{GROUPS}/{group['id']}"

    # Another case of its own name is free.
    renamed = await lab.client.patch(one, json={"display_name": "ANALYSTS"})

    assert renamed.json() == group | {"display_name": "ANALYSTS"}
    assert await groups(lab) == [renamed.json()]
    assert (await lab.client.delete(one)).status_code == 204
    assert await groups(lab) == []
    assert (await lab.client.delete(one)).status_code == 404
    assert [r.getMessage().partition(" (")[0] for r in caplog.records] == [
        "local made group Analysts",
        "local renamed group Analysts",
        "local deleted group ANALYSTS",
    ]


async def test_names_are_unique_in_a_project(lab: Lab) -> None:
    await lab.group("Analysts")
    url = await lab.group("finance")

    for name in ("analysts", "All People"):
        for taken in (
            await lab.client.post(GROUPS, json={"display_name": name}),
            await lab.client.patch(url, json={"display_name": name}),
        ):
            assert (taken.status_code, taken.json()["field"]) == (409, "display_name")
    assert (await lab.client.post(GROUPS, json={"display_name": " "})).status_code == 422

    await lab.client.post("/api/v1/projects", json={"display_name": "finance"})
    other = "/api/v1/projects/@finance/groups"
    assert (await lab.client.post(other, json={"display_name": "Analysts"})).status_code == 201
    assert [group["display_name"] for group in await groups(lab)] == ["Analysts", "finance"]


async def test_people_and_accounts_are_in_any_number_of_groups(lab: Lab) -> None:
    first = await lab.group("a", "person", "service_account")
    await lab.group("b", "service_account")
    etl = await lab.user_id("service_account")
    # Again changes nothing.
    assert (await lab.client.put(f"{first}/members/{etl}")).status_code == 204

    in_groups = [
        {m["email"] or m["service_account"]["name"] for m in group["members"]}
        for group in await groups(lab)
    ]
    assert in_groups == [{"max@example.com", "etl"}, {"etl"}]

    for _ in range(2):
        assert (await lab.client.delete(f"{first}/members/{etl}")).status_code == 204
    assert [len(group["members"]) for group in await groups(lab)] == [1, 1]


async def test_nobody_else_can_be_in_a_group(lab: Lab, session: AsyncSession) -> None:
    url = await lab.group("analysts")
    await lab.group("inner")
    await lab.client.post("/api/v1/projects", json={"display_name": "finance"})
    await lab.client.post("/api/v1/projects/@finance/service-accounts", json={"name": "other"})
    await lab.client.post("/api/v1/users", json={"email": "nina@example.com"})
    ids = {user.email or user.name: user.id for user in await session.scalars(select(User))}
    analysts, inner = (await session.scalars(select(Group).order_by(Group.display_name))).all()

    # A group in a group too.
    for stranger in (ids["nina@example.com"], ids["other"], inner.id, uuid.uuid7()):
        refused = await lab.client.put(f"{url}/members/{stranger}")
        assert refused.status_code == 404, refused.text
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    GroupMember(
                        group_id=analysts.id, user_id=stranger, project_id=analysts.project_id
                    )
                )
    assert [group["members"] for group in await groups(lab)] == [[], []]


async def test_the_database_keeps_grants_of_groups_right(lab: Lab, session: AsyncSession) -> None:
    await lab.group("analysts", "person")
    await lab.give("lab", "read", "analysts")
    await lab.client.post("/api/v1/projects", json={"display_name": "finance"})
    await lab.client.post("/api/v1/projects/@finance/groups", json={"display_name": "theirs"})
    analysts, theirs = (await session.scalars(select(Group).order_by(Group.display_name))).all()
    catalog = (await session.scalars(select(Catalog))).one()
    max_id = uuid.UUID(await lab.user_id("person"))

    for receiver in (
        {"group_id": theirs.id},
        # Exactly one receiver, with one grant.
        {"group_id": analysts.id, "user_id": max_id},
        {"group_id": analysts.id, "all_people": True},
        {"group_id": analysts.id},
    ):
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    Grant(
                        project_id=catalog.project_id,
                        catalog_id=catalog.id,
                        access=Access.READ,
                        **receiver,
                    )
                )
    given = {"object": {"catalog": "lab"}, "access": "read"}
    other = {"receiver": {"kind": "group", "id": theirs.short_id}} | given
    assert (await lab.client.put(GRANTS, json=other)).status_code == 404


async def test_only_owners_see_and_change_groups(lab: Lab, etl: dict[str, str]) -> None:
    url = await lab.group("analysts")
    member = f"{url}/members/{await lab.user_id('service_account')}"
    name = {"display_name": "mine"}

    for method, path, body in (
        ("GET", GROUPS, None),
        ("POST", GROUPS, name),
        ("PATCH", url, name),
        ("DELETE", url, None),
        ("PUT", member, None),
        ("DELETE", member, None),
    ):
        answer = await lab.client.request(method, path, json=body, headers=etl)
        assert answer.status_code == 403, (method, path)


# --- What its grants open -------------------------------------------------------------------


@pytest.mark.parametrize("on", ["lab", "lab.ops", "lab.ops.orders"])
async def test_a_group_with_write_lets_runs_write_and_no_query(lab: Lab, on: str) -> None:
    await lab.group("team", "person", "service_account")

    given = await lab.give(on, "write", "team")

    assert given["receiver"] == lab.receivers["team"] | {"display_name": "team"}
    assert given["state"] == "applied"
    assert [group["grants"] for group in await groups(lab)] == [1]
    (await lab.signed_in()).write(lab.id, OPS, "orders")
    for to in ("person", "service_account"):
        queries = await lab.signed_in(to, Access.READ)
        queries.read(lab.id, OPS, "orders")
        assert not allows(lambda who=queries: who.write(lab.id, OPS, "orders"))
        assert allows(lambda who=queries: who.read(lab.id, RAW, "events")) == (on == "lab")


async def test_a_group_with_read_lets_nobody_write(lab: Lab) -> None:
    await lab.group("team", "person", "service_account")
    await lab.give("lab.ops", "read", "team")

    for to in ("person", "service_account"):
        for access in Access:
            who = await lab.signed_in(to, access)
            who.read(lab.id, OPS, "orders")
            assert not allows(lambda who=who: who.write(lab.id, OPS, "orders"))


async def test_a_member_reaches_what_all_their_grants_give(lab: Lab, etl: dict[str, str]) -> None:
    volume = {"namespace": "ops", "name": "files"}
    made = await lab.client.post(f"{PROJECT}/catalogs/lab/volumes", json=volume)
    assert made.status_code == 201, made.text
    await lab.group("a", "service_account")
    await lab.group("b", "service_account")
    await lab.group("not theirs", "person")
    catalog = f"{PROJECT}/catalogs/lab"

    async def tables(namespace: str) -> list[str] | None:
        path = f"{catalog}/tables?namespace={namespace}"
        answer = await lab.client.get(path, headers=etl)
        return answer.json() if answer.status_code == 200 else None

    async def files() -> int:
        path = f"{catalog}/volumes/ops/files"
        return (await lab.client.get(path, headers=etl)).status_code

    await lab.give("lab", "read", "not theirs")
    assert (await lab.client.get(catalog, headers=etl)).status_code == 404
    await lab.give("lab.ops.orders")
    await lab.give("lab.ops.items", "read", "a")
    await lab.give("lab.raw", "read", "b")
    assert (await tables("ops"), await tables("raw")) == (["items", "orders"], ["events"])
    assert await files() == 404

    on_volume = await lab.give(FILES, "read", "b")

    assert await files() == 200
    await lab.take(on_volume)
    assert await files() == 404


async def test_joining_works_at_once(lab: Lab) -> None:
    url = await lab.group("team")
    await lab.give("lab.ops", "write", "team")
    who = await lab.signed_in()  # its token is issued before
    assert not allows(lambda: who.read(lab.id, OPS, "orders"))

    await lab.client.put(f"{url}/members/{await lab.user_id('service_account')}")

    who.write(lab.id, OPS, "orders")
    # A change of who is in it touches no object.
    assert len(lab.server.access_changes) == 2


@pytest.mark.parametrize("change", ["leave", "take", "lower", "delete"])
async def test_losing_access_through_a_group_works_at_once(lab: Lab, change: str) -> None:
    url = await lab.group("team", "service_account", "person")
    await lab.group("other", "service_account")
    grant = await lab.give("lab.ops", "write", "team")
    await lab.give("lab.raw", "write", "other")
    await lab.give("lab.ops.items")
    who = await lab.signed_in()
    # What a run creates is its own, until that is taken away as well.
    who.create_table(lab.id, make_table(OPS, "mine"))

    if change == "leave":
        left = await lab.client.delete(f"{url}/members/{await lab.user_id('service_account')}")
        assert left.status_code == 204
    elif change == "take":
        await lab.take(grant)
    elif change == "lower":
        await lab.give("lab.ops", "read", "team")
    else:
        assert (await lab.client.delete(url)).status_code == 204

    for table in ("orders", "mine"):
        assert not allows(lambda name=table: who.write(lab.id, OPS, name))
        assert allows(lambda name=table: who.read(lab.id, OPS, name)) == (change == "lower")
    # Its own grant and the other group's still work.
    who.read(lab.id, OPS, "items")
    who.write(lab.id, RAW, "events")
    max_ = await lab.signed_in("person", Access.READ)
    assert allows(lambda: max_.read(lab.id, OPS, "orders")) == (change in ("leave", "lower"))


async def test_deleting_a_group_takes_its_grants_and_roles(lab: Lab) -> None:
    url = await lab.group("team", "person")
    await lab.group("other", "person")
    for on, access in (("lab", "read"), ("lab.ops", "write"), ("lab.ops.gone", "read")):
        await lab.give(on, access, "team")
    kept = [await lab.give("lab.ops", "read", to) for to in ("other", "service_account")]
    assert [(g["display_name"], g["grants"]) for g in await groups(lab)] == [
        ("other", 1),
        ("team", 3),
    ]

    assert (await lab.client.delete(url)).status_code == 204

    assert await lab.grants() == kept
    team = lab.receivers["team"]["id"]
    held = {role.name for role in lab.server.role_members}
    held |= {role.name for _, role in lab.server.role_access}
    assert any(name.startswith("group:") for name in held)
    assert not [name for name in held if team in name]


async def test_renaming_a_group_changes_no_access(lab: Lab, session: AsyncSession) -> None:
    url = await lab.group("team", "service_account")
    await lab.give("lab", "write", "team")
    group = (await session.scalars(select(Group))).one()
    roles = group_roles(group.project_id, group.id)
    assert set(roles.values()) <= lab.server.role_members.keys()
    assert all(str(group.id) in role.name for role in roles.values())
    before = (dict(lab.server.role_members), dict(lab.server.role_access))
    lab.server.fail = True  # it is not even asked

    renamed = await lab.client.patch(url, json={"display_name": "crew"})

    assert renamed.status_code == 200, renamed.text
    assert (lab.server.role_members, lab.server.role_access) == before
    assert [g["receiver"]["display_name"] for g in await lab.grants()] == ["crew"]


@pytest.mark.parametrize("who", ["person", "service_account"])
async def test_who_leaves_the_project_leaves_its_groups(lab: Lab, who: str) -> None:
    await lab.group("team", "person", "service_account")
    await lab.give("lab", "write", "team")
    if who == "person":
        path = f"{PROJECT}/members/{lab.receivers[who]['user_id']}"
    else:
        path = f"{PROJECT}/service-accounts/{lab.receivers[who]['id']}"

    assert (await lab.client.delete(path)).status_code == 204

    ((left,),) = [group["members"] for group in await groups(lab)]
    assert (left["email"] is None) == (who == "person")
    in_roles = [
        subject.is_service_account
        for role, members in lab.server.role_members.items()
        if role.name.startswith("group:")
        for subject in members
    ]
    assert in_roles == [who == "person"] * 3  # two subjects read, one writes
    if who == "person":
        # Nor is Max in it on coming back.
        await lab.client.post(f"{PROJECT}/members", json={"email": "max@example.com"})
        assert [len(group["members"]) for group in await groups(lab)] == [1]


# --- While the catalog server is down, and the full check -----------------------------------


@pytest.mark.parametrize("change", ["leave", "take", "lower", "delete"])
async def test_members_wait_for_a_loss_that_is_not_applied(
    lab: Lab, etl: dict[str, str], session: AsyncSession, change: str
) -> None:
    url = await lab.group("team", "service_account", "person")
    grant = await lab.give("lab.ops", "write", "team")
    account = f"{url}/members/{await lab.user_id('service_account')}"
    assert await query(lab, etl) == 200
    lab.server.fail = True

    if change == "lower":
        changed = await lab.put("lab.ops", "read", "team")
    else:
        path = {"leave": account, "take": f"{GRANTS}/{grant['id']}", "delete": url}[change]
        changed = await lab.client.delete(path)
    assert changed.status_code == 202, changed.text
    lab.server.fail = False

    who = await lab.signed_in()
    who.write(lab.id, OPS, "orders")  # the catalog server still gives it
    assert await query(lab, etl) == 502
    ((*losing,),) = [c["losing"] for c in (await lab.client.get(f"{GRANTS}/waiting")).json()]
    names = {each.get("display_name") or each.get("name") or each["email"] for each in losing}
    assert (
        names
        == {
            "leave": {"etl"},
            "take": {"team"},
            "lower": {"team"},
            "delete": {"etl", "max@example.com"},
        }[change]
    )

    assert await apply_waiting(session, lab.server)

    assert not allows(lambda: who.write(lab.id, OPS, "orders"))
    assert await query(lab, etl) == (200 if change == "lower" else 400)
    assert (await lab.client.get(f"{GRANTS}/waiting")).json() == []


async def test_who_joins_while_a_loss_waits_does_not_get_what_was_taken(
    lab: Lab, etl: dict[str, str], session: AsyncSession
) -> None:
    url = await lab.group("team", "person")
    grant = await lab.give("lab.ops", "read", "team")
    lab.server.fail = True
    assert (await lab.client.delete(f"{GRANTS}/{grant['id']}")).status_code == 202
    lab.server.fail = False

    joined = await lab.client.put(f"{url}/members/{await lab.user_id('service_account')}")

    # The catalog server has the member, but still the grant as well.
    assert joined.status_code == 204, joined.text
    who = await lab.signed_in("service_account", Access.READ)
    who.read(lab.id, OPS, "orders")
    assert await query(lab, etl) == 502

    assert await apply_waiting(session, lab.server)

    assert not allows(lambda: who.read(lab.id, OPS, "orders"))


async def test_who_joins_while_it_is_down_has_access_later(lab: Lab, session: AsyncSession) -> None:
    url = await lab.group("team")
    await lab.give("lab.ops", "write", "team")
    lab.server.fail = True
    joined = await lab.client.put(f"{url}/members/{await lab.user_id('service_account')}")
    lab.server.fail = False
    assert joined.status_code == 202, joined.text
    assert (await lab.client.get(f"{GRANTS}/waiting")).json() == [{"losing": []}]

    assert await apply_waiting(session, lab.server)

    (await lab.signed_in()).write(lab.id, OPS, "orders")


async def test_losing_a_grant_of_ones_own_leaves_the_groups(lab: Lab) -> None:
    """The writing subject is deleted for it, with its place in the groups."""
    await lab.group("team", "service_account")
    await lab.give("lab.raw", "write", "team")
    await lab.take(await lab.give("lab.ops", "write"))

    who = await lab.signed_in()

    who.write(lab.id, RAW, "events")
    assert not allows(lambda: who.read(lab.id, OPS, "orders"))


async def test_the_full_check_puts_groups_right(
    lab: Lab, session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    server = lab.server
    await lab.group("team", "service_account", "person")
    await lab.group("empty")
    await lab.give("lab.ops", "write", "team")

    async def check() -> list[str]:
        caplog.clear()
        assert await check_everything(lambda: nullcontext(session), server, login_enabled=False)
        return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]

    await check()
    right = (dict(server.role_members), dict(server.role_access), set(server.subjects))
    assert await check() == []

    team, empty = (
        group_roles(group.project_id, group.id)
        for group in await session.scalars(select(Group).order_by(Group.display_name.desc()))
    )
    reads = next(iter(s for s in server.role_members[team[Access.READ]] if s.access is Access.READ))
    deleted = group_roles(reads.project_id, uuid.uuid7())[Access.WRITE]
    server.role_members[team[Access.WRITE]] |= {reads}
    server.role_members[empty[Access.READ]] = frozenset({reads})
    server.role_members[deleted] = frozenset({reads})
    server.role_access[lab.id, deleted] = Access.WRITE
    server.role_access = {
        key: access for key, access in server.role_access.items() if key[1] != team[Access.READ]
    }

    repairs = "\n".join(await check())

    assert (server.role_members, server.role_access, server.subjects) == right
    for line in (
        f"took role {team[Access.WRITE]} from {reads}",
        f"took role {empty[Access.READ]} from {reads}",
        f"took all access from {deleted}",
        f"gave read to {team[Access.READ]}",
    ):
        assert line in repairs
    assert await check() == []


async def test_an_unknown_group_is_not_found(lab: Lab) -> None:
    url = f"{GROUPS}/0123456789ab"
    member = f"{url}/members/{await lab.user_id('person')}"
    calls: list[httpx.Response] = [
        await lab.client.patch(url, json={"display_name": "x"}),
        await lab.client.delete(url),
        await lab.client.put(member),
        await lab.client.delete(member),
    ]
    assert [answer.status_code for answer in calls] == [404] * 4
