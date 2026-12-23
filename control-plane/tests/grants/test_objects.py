"""Grants on a catalog, a namespace, or a table: what each lets its receiver do, which object a
name stands for, and grants whose object is not there yet. Against the in-memory catalog
server, where a subject finds what Lakekeeper would let it."""

import logging
from collections.abc import Callable
from contextlib import nullcontext
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog
from control_plane.grants.applier import AccessApplier
from control_plane.grants.full_check import check_everything
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access
from control_plane.ports import CatalogObjectNotFoundError
from tests.conftest import (
    SignedIn,
    apply_waiting,
    grant_object,
    make_table,
)
from tests.grants.conftest import PROJECT, Lab, allows

pytestmark = pytest.mark.anyio

NAMESPACES = f"{PROJECT}/catalogs/lab/namespaces"
MARTS = f"{NAMESPACES}?namespace=marts"


def allowed(lab: Lab, who: SignedIn) -> set[str]:
    """What `who` can do in catalog lab. Tries it all, and so changes the catalog."""
    ops, raw = ("ops",), ("raw",)
    tries: dict[str, Callable[[], None]] = {
        "read it": lambda: who.read(lab.id, ops, "orders"),
        "read beside it": lambda: who.read(lab.id, ops, "items"),
        "read a view beside it": lambda: who.read(lab.id, ops, "recent"),
        "read elsewhere": lambda: who.read(lab.id, raw, "events"),
        "change it": lambda: who.write(lab.id, ops, "orders"),
        "change beside it": lambda: who.write(lab.id, ops, "items"),
        "change elsewhere": lambda: who.write(lab.id, raw, "events"),
        "create a table beside it": lambda: who.create_table(lab.id, make_table(ops, "new")),
        "create a view beside it": lambda: who.create_view(lab.id, ops, "new_view"),
        "create elsewhere": lambda: who.create_table(lab.id, make_table(raw, "new")),
        "create a namespace": lambda: who.create_namespace(lab.id, ("new",)),
        "drop it": lambda: who.drop(lab.id, ops, "orders"),
        "drop beside it": lambda: who.drop(lab.id, ops, "items"),
        "drop elsewhere": lambda: who.drop(lab.id, raw, "events"),
    }
    return {name for name, call in tries.items() if allows(call)}


READ_NAMESPACE = {"read it", "read beside it", "read a view beside it"}
READ_CATALOG = READ_NAMESPACE | {"read elsewhere"}
WRITE_NAMESPACE = READ_NAMESPACE | {
    "change it",
    "change beside it",
    "create a table beside it",
    "create a view beside it",
    "drop it",
    "drop beside it",
}
WRITE_CATALOG = (
    WRITE_NAMESPACE
    | READ_CATALOG
    | {"change elsewhere", "create elsewhere", "create a namespace", "drop elsewhere"}
)


# The access table of docs/projects-and-catalogs.md, for every kind of object and receiver.
@pytest.mark.parametrize(
    ("on", "access", "what"),
    [
        ("lab", "read", READ_CATALOG),
        ("lab", "write", WRITE_CATALOG),
        ("lab.ops", "read", READ_NAMESPACE),
        ("lab.ops", "write", WRITE_NAMESPACE),
        ("lab.ops.orders", "read", {"read it"}),
        ("lab.ops.orders", "write", {"read it", "change it", "drop it"}),
    ],
)
@pytest.mark.parametrize("to", ["person", "service_account", "all_people"])
async def test_what_a_grant_allows(lab: Lab, on: str, access: str, what: set[str], to: str) -> None:
    if to == "all_people" and access == "write":
        assert (await lab.put(on, access, to)).status_code == 422
        return
    # All people is Max too. A person reads and writes as two subjects.
    who = "service_account" if to == "service_account" else "person"
    reading, writing = [await lab.signed_in(who, at) for at in (Access.READ, Access.WRITE)]
    assert allowed(lab, reading) == allowed(lab, writing) == set()

    grant = await lab.give(on, access, to)

    assert (grant["object"], grant["state"]) == (grant_object(on), "applied")
    # Its reading subject never does more than read. Runs of an account that only reads sign
    # in as its writing subject all the same.
    assert allowed(lab, reading) == {name for name in what if name.startswith("read")}
    if access == "write" or to == "service_account":
        assert allowed(lab, writing) == what
    else:
        assert allowed(lab, writing) == set()
    # Nobody else gets anything.
    other = await lab.signed_in("person" if who == "service_account" else "service_account")
    assert allowed(lab, other) == set()

    await lab.take(grant)
    assert allowed(lab, reading) == allowed(lab, writing) == set()


@pytest.mark.parametrize("access", ["read", "write"])
async def test_a_namespaces_grant_covers_what_is_made_later(lab: Lab, access: str) -> None:
    await lab.give("lab.ops", access)
    who = await lab.signed_in()

    lab.server.add_table(lab.id, make_table(("ops",), "later"))
    lab.server.views[lab.id, ("ops",)].add("later_view")
    lab.server.add_table(lab.id, make_table(("ops", "inner"), "deep"))

    who.read(lab.id, ("ops",), "later")
    who.read(lab.id, ("ops",), "later_view")
    who.read(lab.id, ("ops", "inner"), "deep")
    assert not allows(lambda: who.read(lab.id, ("raw",), "events"))


async def test_a_view_is_given_like_a_table(lab: Lab) -> None:
    grant = await lab.give("lab.ops.recent")

    assert grant["state"] == "applied"
    assert allowed(lab, await lab.signed_in()) == {"read a view beside it"}


async def test_the_most_that_grants_give_counts(lab: Lab) -> None:
    await lab.give("lab", "read")
    one = await lab.give("lab.ops.orders", "write")
    who = await lab.signed_in()

    who.write(lab.id, ("ops",), "orders")
    who.read(lab.id, ("raw",), "events")
    assert not allows(lambda: who.write(lab.id, ("ops",), "items"))

    # Each is a grant of its own: taking one leaves the other.
    await lab.take(one)
    who.read(lab.id, ("ops",), "orders")
    assert not allows(lambda: who.write(lab.id, ("ops",), "orders"))


async def test_names_are_compared_without_case(lab: Lab) -> None:
    lab.server.add_table(lab.id, make_table(("Mixed",), "Orders"))

    given = await lab.give("lab.MIXED.ORDERS")
    again = await lab.give("lab.mixed.orders", "write")

    assert given["id"] == again["id"]
    assert again["object"] == grant_object("lab.mixed.orders")
    assert again["state"] == "applied"
    (await lab.signed_in()).write(lab.id, ("Mixed",), "Orders")


async def test_nested_namespaces(lab: Lab) -> None:
    lab.server.add_table(lab.id, make_table(("ops", "inner"), "deep"))
    lab.server.add_table(lab.id, make_table(("ops", "beside"), "deep"))

    grant = await lab.give({"catalog": "lab", "namespace": ["ops", "inner"]})

    on = {"catalog": "lab", "namespace": ["ops", "inner"], "table": None, "volume": None}
    assert grant["object"] == on
    who = await lab.signed_in()
    who.read(lab.id, ("ops", "inner"), "deep")
    assert not allows(lambda: who.read(lab.id, ("ops", "beside"), "deep"))
    assert allowed(lab, who) == set()


async def test_grants_are_listed_by_object(lab: Lab) -> None:
    for on in ("lab.raw", "lab.ops.orders", "lab.ops.items", "lab", "lab.ops"):
        await lab.give(on)
    await lab.give("lab.ops", to="person")

    listed = [grant["object"] for grant in await lab.grants()]

    assert listed == [
        grant_object(on)
        for on in ("lab", "lab.ops", "lab.ops", "lab.ops.items", "lab.ops.orders", "lab.raw")
    ]


async def test_the_log_names_the_object(lab: Lab, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="control_plane.grants")

    for on in ("lab.ops", "lab.ops.orders"):
        await lab.take(await lab.give(on))

    assert [record.getMessage() for record in caplog.records] == [
        f"local {what}"
        for on in ("namespace lab.ops", "table lab.ops.orders")
        for what in (
            f"gave service account etl read on {on} (catalog {lab.id})",
            f"took read on {on} (catalog {lab.id}) from service account etl",
        )
    ]


# --- Names that nothing has yet -----------------------------------------------------------


async def test_write_on_a_missing_namespace_creates_it(lab: Lab) -> None:
    grant = await lab.give("lab.Marts", "write")

    assert (grant["object"], grant["state"]) == (grant_object("lab.marts"), "applied")
    assert ["marts"] in (await lab.client.get(NAMESPACES)).json()
    who = await lab.signed_in()
    who.create_table(lab.id, make_table(("marts",), "orders"))
    # Not a namespace of its own, nor in another one.
    for refused in (
        lambda: who.create_namespace(lab.id, ("more",)),
        lambda: who.create_table(lab.id, make_table(("raw",), "copy")),
    ):
        with pytest.raises(CatalogObjectNotFoundError):
            refused()


@pytest.mark.parametrize(
    ("namespace", "status", "detail"),
    [
        (["no-dash"], 400, "There is no namespace no-dash, and none can be created with that"),
        (["a" * 64], 400, "use at most 63 letters, digits and _"),
        (["missing", "inner"], 404, "missing does not exist"),
    ],
)
async def test_a_namespace_that_cannot_be_created_is_refused(
    lab: Lab, namespace: list[str], status: int, detail: str
) -> None:
    on = {"catalog": "lab", "namespace": namespace}

    refused = await lab.put(on, "write")

    assert refused.status_code == status, refused.text
    assert detail in refused.json()["detail"]
    assert await lab.grants() == []
    # Reading it can wait until somebody makes it.
    assert (await lab.give(on))["state"] == "waiting_for_object"


@pytest.mark.parametrize("access", ["read", "write"])
@pytest.mark.parametrize("on", ["lab.ops.later", "lab.later.orders"])
async def test_a_grant_on_a_missing_table_waits_for_it(lab: Lab, on: str, access: str) -> None:
    grant = await lab.give(on, access)

    assert grant["state"] == "waiting_for_object"
    assert await lab.grants() == [grant]
    assert allowed(lab, await lab.signed_in()) == set()

    # Giving it again applies it, once something has the name.
    _, namespace, table = on.split(".")
    lab.server.add_table(lab.id, make_table((namespace,), table))
    who = await lab.signed_in()
    assert not allows(lambda: who.read(lab.id, (namespace,), table))
    assert await lab.give(on, access) == grant | {"state": "applied"}
    who.read(lab.id, (namespace,), table)
    assert allows(lambda: who.write(lab.id, (namespace,), table)) == (access == "write")


@pytest.mark.parametrize("through", ["namespaces", "volumes", "another grant"])
async def test_a_grant_on_a_missing_namespace_waits_until_it_is_created(
    lab: Lab, through: str
) -> None:
    grant = await lab.give("lab.marts", to="person")
    assert grant["state"] == "waiting_for_object"
    # On a table in it: that is still not there.
    await lab.give("lab.marts.orders", to="person")

    if through == "another grant":
        await lab.give("lab.marts", "write")
    else:
        path, body = {
            "namespaces": (NAMESPACES, {"namespace": ["Marts"]}),
            "volumes": (
                f"{PROJECT}/catalogs/lab/volumes",
                {"namespace": "Marts", "name": "files"},
            ),
        }[through]
        made = await lab.client.post(path, json=body)
        assert made.is_success, made.text

    theirs = [g for g in await lab.grants() if g["receiver"]["kind"] == "person"]
    assert [(g["object"], g["state"]) for g in theirs] == [
        (grant_object("lab.marts"), "applied"),
        (grant_object("lab.marts.orders"), "waiting_for_object"),
    ]


async def test_grants_wait_for_nothing_in_a_catalog_that_is_not_there(
    client: httpx.AsyncClient, lab: Lab
) -> None:
    lab.server.fail = True
    body = {"display_name": "broken", "sql_name": "broken", "all_people_read": True}
    created = await client.post(f"{PROJECT}/catalogs", json=body)
    assert created.json()["status"] == "failed", created.text
    lab.server.fail = False

    (grant,) = await lab.grants()
    assert grant["state"] == "waiting_for_object"
    for on in ("broken.ops", "broken.ops.orders"):
        refused = await lab.put(on)
        assert (refused.status_code, refused.json()["detail"]) == (
            409,
            "Catalog 'broken' is not active",
        )

    assert (await client.post(f"{PROJECT}/catalogs/broken/retry")).json()["status"] == "active"
    assert [g["state"] for g in await lab.grants()] == ["applied"]


# --- A name and its object ----------------------------------------------------------------


@pytest.mark.parametrize("access", ["read", "write"])
async def test_a_grant_does_not_follow_a_renamed_table(
    lab: Lab, applier: AccessApplier, access: str
) -> None:
    grant = await lab.give("lab.ops.orders", access)
    who = await lab.signed_in()
    lab.server.rename(lab.id, ("ops",), "orders", "old_orders")

    # Taking it away reaches the table under its new name.
    await lab.take(grant)
    assert not allows(lambda: who.read(lab.id, ("ops",), "old_orders"))

    # So does applying it again: the table that has the name now gets it.
    lab.server.rename(lab.id, ("ops",), "old_orders", "orders")
    await lab.give("lab.ops.orders", access)
    lab.server.rename(lab.id, ("ops",), "orders", "old_orders")
    lab.server.add_table(lab.id, make_table(("ops",), "orders"))
    await check_everything(lambda: nullcontext(lab.session), lab.server, login_enabled=False)

    who.read(lab.id, ("ops",), "orders")
    assert not allows(lambda: who.read(lab.id, ("ops",), "old_orders"))


async def test_a_renamed_table_has_the_grants_of_its_new_name_only(lab: Lab) -> None:
    await lab.give("lab.ops.orders")
    lab.server.rename(lab.id, ("ops",), "orders", "renamed")

    await lab.give("lab.ops.renamed", to="person")

    person, account = await lab.signed_in("person", Access.READ), await lab.signed_in()
    person.read(lab.id, ("ops",), "renamed")
    assert not allows(lambda: account.read(lab.id, ("ops",), "renamed"))
    assert {g["object"]["table"]: g["state"] for g in await lab.grants()} == {
        "orders": "waiting_for_object",
        "renamed": "applied",
    }


async def test_giving_it_again_reaches_a_table_that_was_made_again(lab: Lab) -> None:
    await lab.give("lab.ops.orders")
    lab.server._forget_object(lab.id, ("ops",), "orders")  # dropped, and created again
    who = await lab.signed_in()
    assert not allows(lambda: who.read(lab.id, ("ops",), "orders"))

    await lab.give("lab.ops.orders")

    who.read(lab.id, ("ops",), "orders")


@pytest.mark.parametrize("change", ["lower", "take"])
async def test_who_loses_write_on_a_namespace_loses_what_it_created(lab: Lab, change: str) -> None:
    grant = await lab.give("lab.ops", "write")
    await lab.give("lab.raw.events", "write")
    who = await lab.signed_in()
    who.create_table(lab.id, make_table(("ops",), "mine"))

    if change == "lower":
        await lab.give("lab.ops", "read")
    else:
        await lab.take(grant)

    assert not allows(lambda: who.write(lab.id, ("ops",), "mine"))
    assert allows(lambda: who.read(lab.id, ("ops",), "mine")) == (change == "lower")
    # Its other grants stay.
    who.write(lab.id, ("raw",), "events")


async def test_who_leaves_loses_every_object(lab: Lab) -> None:
    for on in ("lab.ops", "lab.raw.events", "lab.ops.later"):
        await lab.give(on, "write", to="person")
    who = await lab.signed_in("person")
    lab.server.rename(lab.id, ("raw",), "events", "moved")

    user_id = lab.receivers["person"]["user_id"]
    assert (await lab.client.delete(f"{PROJECT}/members/{user_id}")).status_code == 204

    assert allowed(lab, who) == set()
    assert not allows(lambda: who.read(lab.id, ("raw",), "moved"))
    assert await lab.grants() == []


async def test_a_change_that_stopped_halfway_is_finished(
    lab: Lab, session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catalog server fails after it applied a part, and the object is renamed meanwhile."""
    await lab.give("lab.ops.later", to="person")
    lab.server.add_table(lab.id, make_table(("ops",), "later"))
    set_access = lab.server.set_access

    async def fails_after(*args: Any) -> None:
        await set_access(*args)
        lab.server.fail = True
        lab.server._check()

    monkeypatch.setattr(lab.server, "set_access", fails_after)
    given = await lab.put("lab.ops.later", "write")
    monkeypatch.undo()
    lab.server.fail = False

    assert (given.status_code, given.json()["state"]) == (202, "not_applied")
    account, person = await lab.signed_in(), await lab.signed_in("person", Access.READ)
    account.write(lab.id, ("ops",), "later")
    lab.server.rename(lab.id, ("ops",), "later", "moved")

    assert await apply_waiting(session, lab.server)

    for who in (account, person):
        assert not allows(lambda who=who: who.read(lab.id, ("ops",), "moved"))
    assert [g["state"] for g in await lab.grants()] == ["waiting_for_object"] * 2


# --- Deleting a namespace -----------------------------------------------------------------


async def test_a_deleted_namespace_takes_its_grants(lab: Lab) -> None:
    for on in ("lab.marts", "lab.marts_old", "lab.ops", "lab"):
        await lab.give(on, "write")
    await lab.give("lab.marts.orders", to="person")
    await lab.give({"catalog": "lab", "namespace": ["marts", "inner"], "table": "orders"})

    # Not while something is in it.
    lab.server.add_table(lab.id, make_table(("marts",), "orders"))
    assert (await lab.client.delete(MARTS)).status_code == 409
    assert len(await lab.grants()) == 6
    (await lab.signed_in()).drop(lab.id, ("marts",), "orders")
    assert (await lab.client.delete(MARTS)).status_code == 204

    assert [g["object"] for g in await lab.grants()] == [
        grant_object(on) for on in ("lab", "lab.marts_old", "lab.ops")
    ]
    # Another one of the name starts without them.
    await lab.take(next(g for g in await lab.grants() if g["object"] == grant_object("lab")))
    lab.server.add_table(lab.id, make_table(("marts",), "orders"))
    who = await lab.signed_in()
    assert not allows(lambda: who.read(lab.id, ("marts",), "orders"))


async def test_a_table_moved_out_of_a_deleted_namespace_is_closed(lab: Lab) -> None:
    lab.server.add_table(lab.id, make_table(("marts",), "orders"))
    await lab.give("lab.marts.orders")
    contents = lab.server.contents[lab.id]
    contents["raw",]["moved"] = contents["marts",].pop("orders")
    lab.server.places[lab.id, ("raw",), "moved"] = lab.server.places.pop(
        (lab.id, ("marts",), "orders")
    )
    who = await lab.signed_in()
    who.read(lab.id, ("raw",), "moved")

    assert (await lab.client.delete(MARTS)).status_code == 204

    assert not allows(lambda: who.read(lab.id, ("raw",), "moved"))


# --- What is refused ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "on",
    [
        {"catalog": "lab", "table": "orders"},
        {"catalog": "lab", "namespace": []},
        {"catalog": "lab", "namespace": "ops"},
        {"catalog": "lab", "namespace": ["ops.inner"]},
        {"catalog": "lab", "namespace": [""]},
        {"catalog": "lab", "namespace": ["a", "b", "c", "d", "e"]},
        {"catalog": "lab", "namespace": ["ops"], "table": ""},
        {"catalog": "lab", "namespace": ["ops"], "table": "a\nb"},
        {"catalog": "lab", "namespace": ["ops"], "table": "a" * 129},
        {"catalog": "lab", "volume": "files"},
        {"catalog": "lab", "namespace": ["ops"], "volume": "No-Name"},
        {"catalog": "lab", "namespace": ["ops"], "table": "orders", "volume": "files"},
    ],
)
async def test_an_invalid_object_is_rejected(lab: Lab, on: dict[str, Any]) -> None:
    assert (await lab.put(on)).status_code == 422


async def test_the_database_refuses_a_second_grant_and_a_table_without_a_namespace(
    lab: Lab, session: AsyncSession
) -> None:
    await lab.give("lab.ops", to="all_people")
    await lab.give("lab.ops.orders", to="all_people")
    catalog = (await session.scalars(select(Catalog))).one()

    for namespace, table in (("ops", None), ("ops", "orders"), (None, "orders")):
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    Grant(
                        project_id=catalog.project_id,
                        catalog_id=catalog.id,
                        all_people=True,
                        namespace=namespace,
                        table_name=table,
                        access=Access.READ,
                    )
                )
