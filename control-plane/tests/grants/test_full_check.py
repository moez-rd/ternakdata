"""The check of all access, against an in-memory catalog server that someone changed by hand."""

import logging
import uuid
from contextlib import nullcontext
from functools import partial
from typing import Any

import anyio
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import OpenDb
from control_plane.grants import applier, full_check
from control_plane.grants.applier import AccessApplier, objects_of
from control_plane.grants.full_check import check_everything, keep_checking_everything
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import (
    Access,
    ProjectSubject,
    SubjectRole,
    all_people,
    owners,
)
from control_plane.members.models import ProjectMember
from control_plane.ports import AccessFix, CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, make_table
from tests.grants.conftest import PROJECT, Lab, Sales, allows

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("login_enabled", [True, False])
async def test_it_makes_the_catalog_server_match(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales, login_enabled: bool
) -> None:
    people, managers = all_people(sales.project.id), owners(sales.project.id)
    # What should not be there: someone who left, an old grant, a former platform admin. And
    # the control plane, an operator that is no admin of Ternakdata.
    catalog_server.role_members[people] = sales.readers(sales.nina)
    catalog_server.role_members[managers] = sales.readers(sales.max, None)
    catalog_server.role_access[sales.payroll.id, people] = Access.READ
    catalog_server.subject_access = {
        (sales.prod.id, sales.account(sales.etl, Access.WRITE)): Access.WRITE,
        (sales.payroll.id, sales.account(sales.reader, Access.WRITE)): Access.WRITE,
    }
    catalog_server.operator_subjects = {"ternakdata", f"user:{sales.nina.id}"}

    for _ in range(2):
        await check_everything(
            lambda: nullcontext(session), catalog_server, login_enabled=login_enabled
        )

    # Without a login, the local user reads everything too.
    local = () if login_enabled else (None,)
    assert catalog_server.role_members == {
        people: sales.readers(sales.olivia, sales.max),
        managers: sales.readers(sales.olivia, sales.ada, *local),
    }
    assert catalog_server.role_access == {
        (sales.prod.id, people): Access.READ,
        (sales.prod.id, managers): Access.READ,
        (sales.payroll.id, managers): Access.READ,
    }
    assert catalog_server.operator_subjects == {"ternakdata", f"user:{sales.ada.id}"}
    (max_,) = sales.readers(sales.max)
    # Runs sign in as the subject that writes, also those of an account that only reads.
    assert catalog_server.subject_access == {
        (sales.payroll.id, max_): Access.READ,
        (sales.payroll.id, sales.account(sales.reader, Access.READ)): Access.READ,
        (sales.payroll.id, sales.account(sales.reader, Access.WRITE)): Access.READ,
        (sales.payroll.id, sales.account(sales.etl, Access.READ)): Access.READ,
        (sales.payroll.id, sales.account(sales.etl, Access.WRITE)): Access.WRITE,
    }


async def test_a_project_that_is_not_there_yet_is_left_alone(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    session.add(Project(display_name="Finance", status=ProjectStatus.FAILED))
    await session.commit()

    await check_everything(lambda: nullcontext(session), catalog_server, login_enabled=True)

    assert {role.project_id for role in catalog_server.role_members} == {sales.project.id}


def state(server: FakeCatalogServer) -> tuple[object, ...]:
    """All access on the catalog server."""
    return (
        dict(server.role_members),
        dict(server.role_access),
        dict(server.subject_access),
        dict(server.owners),
        set(server.operator_subjects),
        dict(server.project_rights),
        dict(server.role_rights),
        set(server.unmanaged),
        set(server.subjects),
    )


async def check(lab: Lab) -> bool:
    return await check_everything(lambda: nullcontext(lab.session), lab.server, login_enabled=False)


def repairs(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]


async def test_whatever_someone_changed_by_hand_is_put_right(
    lab: Lab, caplog: pytest.LogCaptureFixture
) -> None:
    server = lab.server
    for on, access, to in (
        ("lab", "read", "all_people"),
        ("lab.ops", "write", "service_account"),
        ("lab.ops.orders", "read", "person"),
        ("lab.ops.recent", "read", "person"),
    ):
        await lab.give(on, access, to)
    server.operator_subjects.add("ternakdata")
    assert await check(lab)
    right = state(server)
    caplog.clear()
    assert await check(lab)
    assert (state(server), repairs(caplog)) == (right, [])

    project_id = next(iter(server.projects))
    people, managers = all_people(project_id), owners(project_id)
    person = (await lab.signed_in("person", Access.READ)).subject
    account = (await lab.signed_in()).subject
    ops, orders, items, recent = (
        server.places[lab.id, ("ops",), name] for name in (None, "orders", "items", "recent")
    )
    stranger = ProjectSubject(uuid.uuid4(), uuid.uuid4(), Access.READ)
    someone = ProjectSubject(project_id, uuid.uuid4(), Access.READ)
    analysts = SubjectRole(project_id, "analysts")

    # Taken away: on the catalog, a namespace, a table and a view, and from the roles.
    del server.role_access[lab.id, people], server.role_access[lab.id, managers]
    for place, who in ((ops, account), (orders, person), (recent, person)):
        server.subject_access = {
            key: access
            for key, access in server.subject_access.items()
            if (key[0], str(key[1])) != (place, who)
        }
    server.role_members[people] = frozenset({someone})
    del server.role_members[managers]
    # Given: on a table, over a role, the project and the server, and a role of their own.
    server.subject_access[items, stranger] = Access.WRITE
    server.role_members[analysts] = frozenset({someone})
    server.role_access[ops, analysts] = Access.WRITE
    server.owners[lab.id, ("raw",), "events"] = person
    server.role_rights[people] = {person}
    server.project_rights[project_id] = {person}
    server.operator_subjects.add(person)
    server.unmanaged.add(lab.id)
    server.subjects |= {str(stranger), str(someone)}

    assert await check(lab)

    assert state(server) == right
    said = "\n".join(repairs(caplog))
    catalog = f"Access repaired on catalog {lab.id}"
    for line in (
        f"Access repaired on the catalog server: took operator from {person}",
        f"Access repaired on project {project_id}: took project from {person}",
        f"Access repaired on project {project_id}: took all access from analysts",
        f"Access repaired on project {project_id}: gave role all-people:read to {person}",
        f"Access repaired on project {project_id}: took role all-people:read from {someone}",
        f"{catalog}: managed access is on",
        f"{catalog}: gave read to all-people:read",
        f"{catalog}, ops: gave write to {account}",
        f"{catalog}, ops.orders: gave read to {person}",
        f"{catalog}, ops.recent: gave read to {person}",
        f"{catalog}, ops.items: took write from {stranger}",
        f"{catalog}, raw.events: took ownership from {person}",
        f"Access repaired: deleted {someone}, who belongs to nobody",
        f"Access repaired: deleted {stranger}, who belongs to nobody",
    ):
        assert line in said
    caplog.clear()
    assert await check(lab)
    assert repairs(caplog) == []


async def test_a_new_object_is_no_repair(lab: Lab, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    account = await lab.signed_in()
    await check(lab)
    lab.server.add_table(lab.id, make_table(("ops",), "fresh"))
    lab.server.owners[lab.id, ("ops",), "fresh"] = account.subject

    assert await check(lab)

    assert not allows(lambda: account.read(lab.id, ("ops",), "fresh"))
    assert repairs(caplog) == []
    assert (
        f"Access set on catalog {lab.id}, ops.fresh: took ownership from {account.subject}"
        in caplog.messages
    )
    # The catalog, 2 namespaces, 4 tables and a view.
    (summary, *_) = (m for m in reversed(caplog.messages) if m.startswith("Access checked in"))
    assert summary.endswith("s: 1 project(s), 8 object(s) read, 0 repair(s)")


async def test_who_belongs_somewhere_stays_known(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    project_id = sales.project.id
    ada = f"user:{sales.ada.id}"
    catalog_server.subjects = {
        "ternakdata",
        ada,
        f"user:{sales.nina.id}",
        *(str(ProjectSubject(project_id, u.id, Access.READ)) for u in (sales.max, sales.nina)),
        str(ProjectSubject(project_id, None, Access.READ)),
        str(sales.account(sales.etl, Access.WRITE)),
        str(sales.account(User(id=uuid.uuid4()), Access.WRITE)),
    }

    await check_everything(lambda: nullcontext(session), catalog_server, login_enabled=True)

    assert catalog_server.subjects == {
        "ternakdata",
        ada,
        *map(str, sales.readers(sales.olivia, sales.max, sales.ada)),
        *(str(sales.account(a, access)) for a in (sales.etl, sales.reader) for access in Access),
    }


async def test_a_refused_project_does_not_hold_up_the_others(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    # The catalog server lost this one.
    session.add(Project(id=uuid.UUID(int=1), display_name="Lost", status=ProjectStatus.ACTIVE))
    await session.commit()

    done = await check_everything(lambda: nullcontext(session), catalog_server, login_enabled=True)

    assert not done
    assert (sales.prod.id, all_people(sales.project.id)) in catalog_server.role_access


async def test_it_ends_while_the_catalog_server_is_down_and_is_tried_again(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    sales: Sales,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            catalog_server.fail = False
        if len(waits) == 5:
            tasks.cancel_scope.cancel()
        await anyio.lowlevel.checkpoint()

    monkeypatch.setattr(full_check.anyio, "sleep", sleep)
    catalog_server.fail = True

    async with anyio.create_task_group() as tasks:
        await keep_checking_everything(
            lambda: nullcontext(session), catalog_server, login_enabled=True
        )

    # Then every hour.
    assert waits == [2, 4, 8, 3600, 3600]
    assert repairs(caplog)[0] == (
        "Access could not be checked, trying again: Catalog server is unreachable"
    )
    assert (sales.prod.id, all_people(sales.project.id)) in catalog_server.role_access


@pytest.mark.parametrize("new", [False, True])
async def test_changes_go_on_during_a_check_and_stay(
    open_db: OpenDb,
    catalog_server: FakeCatalogServer,
    monkeypatch: pytest.MonkeyPatch,
    new: bool,
) -> None:
    """With a session for each, as in the control plane: between two objects of a check, a
    member leaves and another gets a grant."""
    async with open_db() as session:
        sales = Sales()
        await sales.save(session, catalog_server)
        for name in ("a", "b", "c"):
            catalog_server.add_table(sales.prod.id, make_table(("ops",), name))
        await session.commit()
        if not new:
            await check_everything(open_db, catalog_server, login_enabled=True)
        monkeypatch.setattr(applier, "BATCH", 1)
        (max_,) = sales.readers(sales.max)
        reader = sales.account(sales.reader, Access.READ)
        set_access, seen = catalog_server.set_access, 0

        async def change() -> None:
            changes = AccessApplier(session, catalog_server, login_enabled=True)
            with anyio.fail_after(10):
                await changes.lock()
            await session.delete(
                await session.get_one(ProjectMember, (sales.project.id, sales.max.id))
            )
            await changes.commit_members(sales.project.id, leaving=sales.max)
            await changes.lock()
            grant = Grant(
                project_id=sales.project.id,
                user_id=sales.reader.id,
                catalog_id=sales.prod.id,
                namespace="ops",
                table_name="c",
                access=Access.READ,
            )
            session.add(grant)
            await session.flush()
            await changes.commit_grants(objects_of([grant]))
            changed.set()

        changed = anyio.Event()
        async with anyio.create_task_group() as tasks:

            async def slowly(*args: Any) -> list[AccessFix]:
                nonlocal seen
                seen += 1
                if seen == 3:  # in the middle: this one still has the lock
                    tasks.start_soon(change)
                await anyio.sleep(0.05)
                return await set_access(*args)

            monkeypatch.setattr(catalog_server, "set_access", slowly)
            assert await check_everything(open_db, catalog_server, login_enabled=True)
            with anyio.fail_after(10):
                await changed.wait()

        place = catalog_server.places[sales.prod.id, ("ops",), "c"]
        assert catalog_server.subject_access[place, reader] is Access.READ
        assert str(max_) not in catalog_server.subjects
        assert max_ not in catalog_server.role_members[all_people(sales.project.id)]


async def test_it_rests_between_batches(lab: Lab, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(applier, "BATCH", 3)
    set_access = lab.server.set_access

    async def slowly(*args: Any) -> list[AccessFix]:
        await wait(0.02)
        return await set_access(*args)

    rests: list[float] = []

    async def sleep(seconds: float) -> None:
        rests.append(seconds)
        # The lock is free, and what it did is kept.
        assert not lab.session.in_transaction()

    wait = anyio.sleep
    monkeypatch.setattr(lab.server, "set_access", slowly)
    monkeypatch.setattr(full_check.anyio, "sleep", sleep)

    assert await check(lab)

    # 2 namespaces, 3 tables and a view, 3 at a time.
    assert len(rests) == 2
    assert min(rests) >= 3 * 3 * 0.02


async def test_a_refused_object_does_not_hold_up_the_others(
    lab: Lab, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    assert await check(lab)
    account = await lab.signed_in()
    names = ("orders", "items")
    for name in names:
        lab.server.owners[lab.id, ("ops",), name] = account.subject
    bad = await lab.server.find_object(lab.id, ("ops",), "orders")
    set_access = lab.server.set_access

    async def refuses(place: str, *args: Any) -> list[AccessFix]:
        if place == bad:
            raise CatalogServerError("Lakekeeper returned 500")
        return await set_access(place, *args)

    monkeypatch.setattr(lab.server, "set_access", refuses)
    caplog.clear()

    assert not await check(lab)

    assert [allows(partial(account.read, lab.id, ("ops",), n)) for n in names] == [True, False]
    assert repairs(caplog)[0] == (
        f"Access to catalog {lab.id}, ops.orders could not be checked: Lakekeeper returned 500"
    )


async def test_a_catalog_deleted_during_a_check_ends_it(
    lab: Lab, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(applier, "BATCH", 1)

    async def delete_it(_: float) -> None:
        lab.server.contents.clear()
        lab.server.views.clear()
        url = f"{PROJECT}/catalogs/lab?confirm_sql_name=lab"
        assert (await lab.client.delete(url)).status_code == 204

    monkeypatch.setattr(full_check.anyio, "sleep", delete_it)
    lab.server.access_changes.clear()

    assert await check(lab)

    assert len(lab.server.access_changes) == 2  # the catalog, and one object in it


async def test_one_control_plane_checks_at_a_time(
    open_db: OpenDb, catalog_server: FakeCatalogServer
) -> None:
    async with open_db() as other:
        await other.execute(select(func.pg_advisory_xact_lock(full_check.CHECK_LOCK_ID)))
        catalog_server.fail = True

        # It would raise if it asked the catalog server.
        assert await check_everything(open_db, catalog_server, login_enabled=True)
