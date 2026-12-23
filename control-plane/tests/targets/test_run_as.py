"""The service account ingestions and transformations run as."""

from typing import Any

import httpx
import pytest
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.runs.models import RunStatus
from control_plane.targets.models import Target
from control_plane.users.models import User
from tests.conftest import FakeOrchestrator, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
RUNS = f"{PROJECT}/runs"
BODIES: dict[str, dict[str, Any]] = {
    "ingestions": {
        "display_name": "shop",
        "connection_id": "@shop",
        "catalog": "lab",
        "namespace": "shop_raw",
        "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
    },
    "transformations": {
        "display_name": "mart",
        "kind": "dbt",
        "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
        "catalog": "lab",
        "namespace": "mart",
    },
}
# Each test runs for a target of each kind.
KIND = pytest.mark.parametrize("kind", list(BODIES))


@pytest.fixture(autouse=True)
async def accounts(client: httpx.AsyncClient) -> dict[str, str]:
    """Projects sales, with catalog lab, connection shop and service accounts etl and nightly,
    and finance, with other. The accounts' ids, by name."""
    ids = {}
    for project, names in {"sales": ["etl", "nightly"], "finance": ["other"]}.items():
        await client.post("/api/v1/projects", json={"display_name": project})
        for name in names:
            created = await client.post(
                f"/api/v1/projects/@{project}/service-accounts", json={"name": name}
            )
            ids[name] = created.json()["id"]
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    for account in ("etl", "nightly"):
        await give(client, account, "write", "lab")
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )
    return ids


async def create(client: httpx.AsyncClient, kind: str, run_as_id: str = "@etl") -> str:
    """Creates a target of the kind. Its path."""
    response = await client.post(f"{PROJECT}/{kind}", json=BODIES[kind] | {"run_as_id": run_as_id})
    assert response.status_code == 201, response.text
    return f"{PROJECT}/{kind}/{response.json()['id']}"


async def queue(client: httpx.AsyncClient, target: str) -> str:
    response = await client.post(f"{target}/runs")
    assert response.status_code == 202, response.text
    assert response.json()["run_as"] is None
    return response.json()["id"]


async def runs_as(client: httpx.AsyncClient, run_id: str) -> str | None:
    account = (await client.get(f"{RUNS}/{run_id}")).json()["run_as"]
    return account and account["name"]


async def enable(client: httpx.AsyncClient, account_id: str, enabled: bool) -> None:
    path = f"{PROJECT}/service-accounts/{account_id}"
    assert (await client.patch(path, json={"enabled": enabled})).status_code == 200


# --- On a target ------------------------------------------------------------------------


@KIND
async def test_a_target_names_its_account(
    client: httpx.AsyncClient, accounts: dict[str, str], kind: str
) -> None:
    target = await create(client, kind)

    created = (await client.get(target)).json()["run_as"]
    renamed = await client.patch(target, json={"display_name": "other"})
    changed = await client.patch(target, json={"run_as_id": "@nightly"})

    assert created == {"id": accounts["etl"], "name": "etl", "enabled": True}
    assert renamed.json()["run_as"] == created
    assert changed.json()["run_as"]["name"] == "nightly"
    [listed] = (await client.get(f"{PROJECT}/{kind}")).json()
    assert listed["run_as"]["name"] == "nightly"


@KIND
async def test_it_needs_an_account_of_its_project(
    client: httpx.AsyncClient, accounts: dict[str, str], kind: str
) -> None:
    target = await create(client, kind)
    other = {"display_name": "other", "run_as_id": accounts["other"]}
    refused = {"detail": f"Project 'sales' has no service account '{accounts['other']}'"}

    without = await client.post(f"{PROJECT}/{kind}", json=BODIES[kind])
    created = await client.post(f"{PROJECT}/{kind}", json=BODIES[kind] | other)
    changed = await client.patch(target, json=other)

    assert without.status_code == 422
    assert (created.status_code, created.json()) == (400, refused)
    assert (changed.status_code, changed.json()) == (400, refused)


@pytest.mark.parametrize("name", [None, "other"])
async def test_the_database_refuses_any_other_account(
    client: httpx.AsyncClient, session: AsyncSession, accounts: dict[str, str], name: str | None
) -> None:
    await create(client, "ingestions")
    account = await session.scalar(select(User.id).where(User.name == name)) if name else None

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(update(Target).values(run_as_id=account))


# --- On its runs ------------------------------------------------------------------------


@KIND
async def test_a_run_records_the_account_it_starts_with(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, kind: str
) -> None:
    target = await create(client, kind)
    running = await queue(client, target)
    await orchestrator.claimed_spec(running)
    waiting = await queue(client, target)

    await client.patch(target, json={"run_as_id": "@nightly"})
    # Asked again, the running run stays as it started.
    await orchestrator.spec(running)
    assert await runs_as(client, running) == "etl"
    assert await runs_as(client, waiting) is None
    await orchestrator.finish(running, RunStatus.SUCCEEDED)
    await orchestrator.claimed_spec(waiting)

    assert await runs_as(client, waiting) == "nightly"
    assert await runs_as(client, running) == "etl"


@KIND
async def test_run_now_is_refused_with_a_disabled_account(
    client: httpx.AsyncClient, accounts: dict[str, str], kind: str
) -> None:
    target = await create(client, kind)
    label = f"{kind.removesuffix('s').capitalize()} '{BODIES[kind]['display_name']}'"
    job = {
        "display_name": "daily",
        "target": {"kind": kind.removesuffix("s"), "id": target.rsplit("/", 1)[1]},
    }
    await client.post(f"{PROJECT}/jobs", json=job)
    await enable(client, accounts["etl"], False)

    for path in (target, f"{PROJECT}/jobs/@daily"):
        refused = await client.post(f"{path}/runs")
        assert refused.status_code == 409
        assert refused.json()["detail"] == (
            f"{label} runs as service account 'etl', which is disabled: an owner enables it or "
            "picks another one"
        )

    assert (await client.get(target)).json()["run_as"]["enabled"] is False
    await enable(client, accounts["etl"], True)
    await queue(client, target)


@KIND
async def test_a_queued_run_fails_with_a_disabled_account(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, accounts: dict[str, str], kind: str
) -> None:
    # As one that a schedule, an after trigger or a retry queued.
    run_id = await queue(client, await create(client, kind))
    await enable(client, accounts["etl"], False)
    await orchestrator.claim(run_id)

    refused = await orchestrator.spec(run_id)

    assert refused.status_code == 422
    assert "service account 'etl', which is disabled" in refused.json()["detail"]


# --- On the account ---------------------------------------------------------------------


async def test_an_account_lists_its_targets_and_stays_while_it_has_any(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, accounts: dict[str, str]
) -> None:
    targets = [await create(client, kind) for kind in BODIES]
    run_id = await queue(client, targets[0])
    await orchestrator.claimed_spec(run_id)
    account = f"{PROJECT}/service-accounts/{accounts['etl']}"

    listed = (await client.get(account)).json()["targets"]
    refused = await client.delete(account)

    assert [(t["kind"], t["display_name"]) for t in listed] == [
        ("transformation", "mart"),
        ("ingestion", "shop"),
    ]
    assert refused.status_code == 409
    assert refused.json()["detail"] == (
        "Service account 'etl' cannot be deleted while these run as it: transformation 'mart', "
        "ingestion 'shop'. Pick another account for them first"
    )
    for target in targets:
        await client.patch(target, json={"run_as_id": "@nightly"})
    assert (await client.get(account)).json()["targets"] == []
    assert (await client.delete(account)).status_code == 204
    # Its runs stay, without it.
    session = orchestrator.session
    session.expire_all()
    assert await runs_as(client, run_id) is None


async def test_the_database_keeps_an_account_a_target_runs_as(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client, "ingestions")
    etl = (await session.scalars(select(User).where(User.name == "etl"))).one()

    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.delete(etl)


async def test_a_project_is_deleted_with_its_accounts_and_targets(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    for kind in BODIES:
        await create(client, kind)

    # Catalogs go first, with their targets.
    catalog = await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})
    project = await client.delete(PROJECT, params={"confirm_name": "sales"})

    assert (catalog.status_code, project.status_code) == (204, 204), catalog.text
    assert (await session.scalars(select(Target.id))).all() == []
    left = await session.scalars(select(User.name).where(User.project_id.is_not(None)))
    assert left.all() == ["other"]
