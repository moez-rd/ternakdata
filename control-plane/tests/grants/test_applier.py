"""Applying people and grants to the catalog server, against the in-memory one."""

import logging
from contextlib import nullcontext
from functools import partial

import anyio
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.grants.applier import (
    AccessApplier,
    keep_applying_changes,
)
from control_plane.grants.full_check import check_everything
from control_plane.grants.losses import loss_waits
from control_plane.grants.models import AccessChange
from control_plane.issuer.subjects import (
    Access,
    all_people,
)
from control_plane.members.models import ProjectMember
from control_plane.projects.models import Project, ProjectStatus
from tests.conftest import FakeCatalogServer, apply_waiting
from tests.grants.conftest import Sales

pytestmark = pytest.mark.anyio


async def test_a_change_waits_until_the_catalog_server_is_up(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    applier: AccessApplier,
    sales: Sales,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    project_id, max_id = sales.project.id, sales.max.id
    await check_everything(lambda: nullcontext(session), catalog_server, login_enabled=True)
    caplog.clear()
    before = dict(catalog_server.role_members)
    catalog_server.fail = True

    await applier.lock()
    await session.delete(await session.get_one(ProjectMember, (project_id, max_id)))
    await applier.commit_members(project_id, losing=[max_id])

    assert applier.waiting
    assert await session.get(ProjectMember, (project_id, max_id)) is None
    assert catalog_server.role_members == before
    # Said once, however often it is tried.
    for _ in range(3):
        assert not await apply_waiting(session, catalog_server)
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert warnings == ["A change of access is not applied yet: Catalog server is unreachable"]

    # As a control plane that starts now does: nothing but the row is left of the change.
    session.expunge_all()
    monkeypatch.setattr("control_plane.grants.applier.INTERVAL", 0.01)
    keep = partial(
        keep_applying_changes,
        lambda: nullcontext(session),
        catalog_server,
        login_enabled=True,
    )
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(keep)
        await anyio.sleep(0.05)
        assert catalog_server.role_members == before
        catalog_server.fail = False
        for _ in range(100):
            if catalog_server.role_members != before:
                break
            await anyio.sleep(0.05)
        # It ends between two rounds, not in one: both use this test's session.
        monkeypatch.setattr("control_plane.grants.applier.INTERVAL", 60)
        await anyio.sleep(0.5)
        tasks.cancel_scope.cancel()

    assert catalog_server.role_members[all_people(project_id)] == sales.readers(sales.olivia)
    assert (await session.scalars(select(AccessChange))).all() == []


async def test_a_refused_change_does_not_hold_up_the_others(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    project_id = sales.project.id
    # The catalog server lost this project: it refuses every change in it.
    lost = Project(display_name="Lost", status=ProjectStatus.ACTIVE)
    session.add(lost)
    await session.flush()
    session.add_all([AccessChange(project_id=p, members=True) for p in (lost.id, project_id)])
    await session.commit()

    assert not await apply_waiting(session, catalog_server)

    assert catalog_server.role_members[all_people(project_id)] == sales.readers(
        sales.olivia, sales.max
    )
    (left,) = await session.scalars(select(AccessChange))
    assert (left.project_id, left.failed) == (lost.id, True)

    # One that does not answer is not asked again for each of them.
    session.add(AccessChange(project_id=project_id, members=True))
    await session.commit()
    catalog_server.fail = True
    assert not await apply_waiting(session, catalog_server)
    failed = await session.scalars(select(AccessChange.failed).order_by(AccessChange.id))
    assert failed.all() == [True, False]


async def test_a_token_waits_for_a_change_that_is_being_applied(
    session: AsyncSession, sales: Sales, monkeypatch: pytest.MonkeyPatch
) -> None:
    (max_,) = sales.readers(sales.max)
    etl = sales.account(sales.etl, Access.READ)
    change = AccessChange(project_id=sales.project.id, all_people_lose=True)
    session.add(change)
    await session.commit()
    sleeps = 0

    async def applied_meanwhile(_: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 3:
            await session.delete(change)
            await session.commit()

    monkeypatch.setattr("control_plane.grants.losses.anyio.sleep", applied_meanwhile)

    assert not await loss_waits(session, etl)  # no person
    assert sleeps == 0
    assert not await loss_waits(session, max_)
    assert sleeps == 3
