"""Who sees what a run was asked, why it failed, what it gave, its log and its output."""

import dataclasses
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from mcp import Client
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.mcp_server.server import create_mcp_server
from control_plane.runs.models import Run, RunStatus
from control_plane.runtime import Runtime
from control_plane.sealing import SecretBox
from control_plane.targets.models import Target, TargetKind
from control_plane.users.admission import principal_of
from control_plane.users.models import User
from tests.conftest import FakeOrchestrator, FakeRunOutputStorage, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
RUNS = f"{PROJECT}/runs"
SHOP = {
    "display_name": "shop",
    "connection_id": "@shop",
    "catalog": "lab",
    "namespace": "shop_raw",
    "run_as_id": "@etl",
    "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
}
DAILY = {
    "display_name": "daily",
    "kind": "dbt",
    "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
    "catalog": "lab",
    "namespace": "analytics",
    "run_as_id": "@etl",
}
REPORT = {
    "display_name": "report",
    "script": {
        "code": {
            "kind": "workspace",
            "workspace_id": "@Shared",
            "folder": "reports",
            "main": "report.ipynb",
        },
        "run_as_id": "@etl",
    },
    "parameters": [{"name": "day", "type": "date", "value": "2026-12-19"}],
}
# The path of each target, with the result its runs report. A script is part of its job.
TARGETS: dict[str, tuple[str, dict[str, Any]]] = {
    "ingestion": (f"{PROJECT}/ingestions/@shop", {"tables": [{"name": "orders", "rows": 3}]}),
    "transformation": (f"{PROJECT}/transformations/@daily", {"commit": "9f8e7d6", "nodes": []}),
    "script": (f"{PROJECT}/jobs/@report", {"commit": None, "nodes": []}),
}
# The job that runs each target.
JOBS = {
    "ingestion": f"{PROJECT}/jobs/@shop job",
    "transformation": f"{PROJECT}/jobs/@daily job",
    "script": f"{PROJECT}/jobs/@report",
}
KIND = pytest.mark.parametrize("kind", list(TARGETS))
# A script starts without a grant.
NOT_SCRIPT = pytest.mark.parametrize("kind", ["ingestion", "transformation"])

# Olivia owns sales, Max may use etl and Mia, another member, may not. nightly is an account of
# the project like etl.
WITH = ("admin", "olivia", "max", "etl")
WITHOUT = ("mia", "nightly")
WHO = pytest.mark.parametrize("who", [*WITH, *WITHOUT])


class World:
    def __init__(self, app: FastAPI, client: httpx.AsyncClient, session: AsyncSession) -> None:
        self.app = app
        self.client = client
        self.session = session
        self.people: dict[str, Principal] = {"admin": LOCAL_PRINCIPAL}

    async def add(self, who: str, **where: str) -> None:
        user = (await self.session.scalars(select(User).filter_by(**where))).one()
        self.people[who] = principal_of(user, ())

    def sign_in(self, who: str) -> None:
        self.app.dependency_overrides[get_principal] = lambda: self.people[who]

    async def get(self, who: str, path: str) -> Any:
        self.sign_in(who)
        response = await self.client.get(path)
        self.sign_in("admin")
        assert response.status_code == 200, response.text
        return response.json()

    async def post(self, who: str, path: str) -> dict[str, Any]:
        self.sign_in(who)
        response = await self.client.post(path)
        self.sign_in("admin")
        assert response.status_code in (200, 202), response.text
        return response.json()

    async def refusal(self, who: str, path: str) -> str | None:
        """Why the caller may not read it, or None when they may."""
        self.sign_in(who)
        response = await self.client.get(path)
        self.sign_in("admin")
        if response.status_code == 200:
            return None
        assert response.status_code == 403, response.text
        return response.json()["detail"]


@pytest.fixture(autouse=True)
async def world(app: FastAPI, client: httpx.AsyncClient, session: AsyncSession) -> World:
    world = World(app, client, session)
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    accounts = {}
    for name in ("etl", "nightly"):
        created = await client.post(f"{PROJECT}/service-accounts", json={"name": name})
        accounts[name] = created.json()["id"]
        await world.add(name, name=name)
        await give(client, name, "write", "lab")
    for name, role in {"olivia": "owner", "max": "member", "mia": "member"}.items():
        email = f"{name}@example.com"
        await client.post(f"{PROJECT}/members", json={"email": email, "role": role})
        await world.add(name, email=email)
    max_id = world.people["max"].user_id
    given = await client.put(f"{PROJECT}/service-accounts/{accounts['etl']}/users/{max_id}")
    assert given.status_code == 204, given.text
    connection = {
        "display_name": "shop",
        "kind": "postgres",
        "settings": {"host": "db", "database": "shop", "user": "reader"},
        "secret": "s3cret",
    }
    await client.post(f"{PROJECT}/connections", json=connection)
    for path, body in (("ingestions", SHOP), ("transformations", DAILY)):
        created = await client.post(f"{PROJECT}/{path}", json=body)
        assert created.status_code == 201, created.text
    for kind, name in (("ingestion", "shop"), ("transformation", "daily")):
        job = {"display_name": f"{name} job", "target": {"kind": kind, "id": f"@{name}"}}
        created = await client.post(f"{PROJECT}/jobs", json=job)
        assert created.status_code == 201, created.text
    notebook = '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}'
    file = {"path": "reports/report.ipynb", "content": notebook}
    await client.post(f"{PROJECT}/workspaces/@Shared/files", json=file)
    created = await client.post(f"{PROJECT}/jobs", json=REPORT)
    assert created.status_code == 201, created.text
    return world


async def failed_run(world: World, orchestrator: FakeOrchestrator, kind: str) -> str:
    """A run of the target's job that ran as etl and failed, with a result and a log."""
    result = TARGETS[kind][1]
    run_id = (await world.post("admin", f"{JOBS[kind]}/runs"))["id"]
    await orchestrator.claimed_spec(run_id)
    await orchestrator.log(run_id, "customer 42 is unknown\n")
    await orchestrator.finish(
        run_id, RunStatus.FAILED, result=result, error="customer 42 is unknown"
    )
    return run_id


def shows(run: dict[str, Any]) -> bool:
    """Whether the run shows its details; if not, that all of them are left out."""
    if not run["details_visible"]:
        assert not run["parameters"]
        assert (run["result"], run["error"]) == (None, None)
    return run["details_visible"]


async def test_these_tests_cover_every_endpoint_that_returns_runs(app: FastAPI) -> None:
    returning = {
        (method, path.removeprefix("/api/v1/projects/{project_id}"))
        for path, methods in app.openapi()["paths"].items()
        for method, operation in methods.items()
        if "/RunRead'" in str(operation["responses"])
    }

    assert returning == {
        ("get", "/runs"),
        ("get", "/runs/{run_id}"),
        ("post", "/runs/{run_id}/cancel"),
        ("get", "/ingestions/{ingestion_id}/runs"),
        ("post", "/ingestions/{ingestion_id}/runs"),
        ("get", "/transformations/{transformation_id}/runs"),
        ("post", "/transformations/{transformation_id}/runs"),
        ("get", "/jobs/{job_id}/runs"),
        ("post", "/jobs/{job_id}/runs"),
    }


@WHO
@KIND
async def test_only_who_may_use_the_account_sees_the_details(
    world: World, orchestrator: FakeOrchestrator, kind: str, who: str
) -> None:
    run_id = await failed_run(world, orchestrator, kind)
    path, result = TARGETS[kind]

    read = await world.get(who, f"{RUNS}/{run_id}")
    lists = [await world.get(who, f"{of}/runs") for of in (PROJECT, path, JOBS[kind])]

    assert lists == [[read]] * 3
    assert shows(read) is (who in WITH)
    # What everyone sees.
    assert (read["status"], read["cause"], read["attempt"]) == ("failed", "manual", 1)
    assert read["run_as"]["name"] == "etl"
    assert read["started_at"] is not None
    assert read["finished_at"] is not None
    assert read["commit"] == result.get("commit")
    if who in WITH:
        assert read["error"] == "customer 42 is unknown"
        assert read["result"] == result
        assert read["parameters"]


@WHO
@KIND
async def test_the_log_is_refused_naming_the_account(
    world: World, orchestrator: FakeOrchestrator, kind: str, who: str
) -> None:
    run_id = await failed_run(world, orchestrator, kind)

    log = await world.refusal(who, f"{RUNS}/{run_id}/logs")

    only = "Only people who may use service account 'etl' can see the run's log"
    assert log == (None if who in WITH else only)


@WHO
async def test_the_output_is_refused_naming_the_account(
    world: World,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
    session: AsyncSession,
    who: str,
) -> None:
    run_id = await failed_run(world, orchestrator, "script")
    run = await session.get_one(Run, UUID(run_id))
    await run_outputs.put(run.target_id, run.id, b"{}")

    output = await world.refusal(who, f"{RUNS}/{run_id}/output")

    only = "Only people who may use service account 'etl' can see the run's output"
    assert output == (None if who in WITH else only)


@WHO
@KIND
async def test_starting_and_cancelling_a_run_shows_no_more(
    world: World, kind: str, who: str
) -> None:
    for start in {TARGETS[kind][0], JOBS[kind]}:
        # Who started it gets no exception.
        started = await world.post(who, f"{start}/runs")
        cancelled = await world.post(who, f"{RUNS}/{started['id']}/cancel")

        assert shows(started) is (who in WITH)
        assert shows(cancelled) is (who in WITH)
        assert cancelled["status"] == "cancelled"


@WHO
async def test_agents_see_the_same(
    world: World, orchestrator: FakeOrchestrator, runtime: Runtime, who: str
) -> None:
    await failed_run(world, orchestrator, "ingestion")
    ingestion = await world.get("admin", TARGETS["ingestion"][0])
    [project] = await world.get("admin", "/api/v1/projects")
    asked = {"project": project["id"], "ingestion": ingestion["id"]}
    server = create_mcp_server(runtime.open_mcp_services, caller=lambda ctx: world.people[who])

    async with Client(server) as agent:
        listed = (await agent.call_tool("list_runs", asked)).structured_content
        started = (await agent.call_tool("run_ingestion", asked)).structured_content

    assert listed is not None
    assert started is not None
    [run] = listed["result"]
    assert run["status"] == "failed"
    assert run["details_visible"] is started["details_visible"] is (who in WITH)
    if who in WITH:
        assert run["error"] == "customer 42 is unknown"
        assert run["tables"] == [{"name": "orders", "rows": 3}]
    else:
        assert (run["error"], run["tables"]) == (None, None)


# --- Which account decides --------------------------------------------------------------


async def seen_by(world: World, run_id: str) -> dict[str, bool]:
    """Who sees the run's details, checked on its log too."""
    seen = {}
    for who in ("olivia", "max", "mia", "nightly"):
        seen[who] = shows(await world.get(who, f"{RUNS}/{run_id}"))
        assert (await world.refusal(who, f"{RUNS}/{run_id}/logs") is None) is seen[who]
    return seen


ETL_USERS = {"olivia": True, "max": True, "mia": False, "nightly": False}
NIGHTLY_USERS = {"olivia": True, "max": False, "mia": False, "nightly": True}
OWNERS = {"olivia": True, "max": False, "mia": False, "nightly": False}


@KIND
async def test_the_account_the_run_recorded_decides(
    world: World, orchestrator: FakeOrchestrator, kind: str
) -> None:
    ran = await failed_run(world, orchestrator, kind)
    path = TARGETS[kind][0]

    async def run_as(account: str) -> None:
        change: dict[str, Any] = {"run_as_id": account}
        body = {"script": change} if kind == "script" else change
        assert (await world.client.patch(path, json=body)).status_code == 200

    queued = (await world.post("admin", f"{path}/runs"))["id"]
    assert await seen_by(world, queued) == ETL_USERS

    await run_as("@nightly")

    assert await seen_by(world, ran) == ETL_USERS
    # It takes the account its target has when it starts.
    assert await seen_by(world, queued) == NIGHTLY_USERS
    await orchestrator.claimed_spec(queued)
    await run_as("@etl")
    assert await seen_by(world, queued) == NIGHTLY_USERS


async def test_only_owners_see_the_details_once_the_account_is_deleted(
    world: World, orchestrator: FakeOrchestrator, session: AsyncSession
) -> None:
    run_id = await failed_run(world, orchestrator, "ingestion")
    await session.execute(delete(Target).where(Target.kind == TargetKind.SCRIPT))
    for kind in ("ingestion", "transformation"):
        await world.client.patch(TARGETS[kind][0], json={"run_as_id": "@nightly"})
    accounts = await world.get("admin", f"{PROJECT}/service-accounts")
    [etl] = [a["id"] for a in accounts if a["name"] == "etl"]
    deleted = await world.client.delete(f"{PROJECT}/service-accounts/{etl}")
    assert deleted.status_code == 204, deleted.text
    session.expire_all()

    # Not the users of the account its target has now.
    assert await seen_by(world, run_id) == OWNERS
    assert await world.refusal("max", f"{RUNS}/{run_id}/logs") == (
        "Only project owners can see the run's log: the run has no service account on record"
    )


@pytest.mark.parametrize("why", ["disabled account", "unreadable secret"])
async def test_a_run_that_cannot_start_tells_the_users_of_its_account(
    world: World, app: FastAPI, orchestrator: FakeOrchestrator, why: str
) -> None:
    path = TARGETS["ingestion"][0]
    run_id = (await world.post("admin", f"{path}/runs"))["id"]
    if why == "disabled account":
        accounts = await world.get("admin", f"{PROJECT}/service-accounts")
        [etl] = [a["id"] for a in accounts if a["name"] == "etl"]
        await world.client.patch(f"{PROJECT}/service-accounts/{etl}", json={"enabled": False})
    else:
        other_key = SecretBox("another-test-key-that-is-long-enough")
        app.state.runtime = dataclasses.replace(app.state.runtime, secret_box=other_key)
    await orchestrator.claim(run_id)
    refused = await orchestrator.spec(run_id)
    assert refused.status_code == 422
    await orchestrator.finish(run_id, RunStatus.FAILED, error=refused.json()["detail"])

    await world.client.patch(path, json={"run_as_id": "@nightly"})

    assert await seen_by(world, run_id) == ETL_USERS
    assert (await world.get("max", f"{RUNS}/{run_id}"))["error"] == refused.json()["detail"]


@NOT_SCRIPT
async def test_every_member_sees_which_grant_a_run_misses(
    world: World, orchestrator: FakeOrchestrator, kind: str
) -> None:
    """Whatever started it, and nothing else of its details."""
    path = TARGETS[kind][0]
    job = f"{PROJECT}/jobs/@{path.rsplit('@', 1)[1]} job"
    await give(world.client, "etl", "read", "lab")
    for start in (path, job):
        run_id = (await world.post("admin", f"{start}/runs"))["id"]
        await orchestrator.claim(run_id)
        refused = await orchestrator.spec(run_id)
        assert refused.status_code == 422
        await orchestrator.finish(run_id, RunStatus.FAILED, error=refused.json()["detail"])

        run = await world.get("mia", f"{RUNS}/{run_id}")
        assert "'etl' has no write access to namespace 'lab." in run["error"]
        assert run["error"] == (await world.get("max", f"{RUNS}/{run_id}"))["error"]
        assert (run["details_visible"], run["parameters"], run["result"]) == (False, {}, None)
        assert await world.refusal("mia", f"{RUNS}/{run_id}/logs") is not None

    # Once it may write, the error of a run is hidden again: it can hold data.
    await give(world.client, "etl", "write", "lab")
    assert await seen_by(world, await failed_run(world, orchestrator, kind)) == ETL_USERS


async def test_the_details_go_with_use_permission(
    world: World, orchestrator: FakeOrchestrator
) -> None:
    run_id = await failed_run(world, orchestrator, "ingestion")
    accounts = await world.get("admin", f"{PROJECT}/service-accounts")
    [etl] = [a["id"] for a in accounts if a["name"] == "etl"]
    users = f"{PROJECT}/service-accounts/{etl}/users"

    await world.client.delete(f"{users}/{world.people['max'].user_id}")
    await world.client.put(f"{users}/{world.people['mia'].user_id}")

    assert await seen_by(world, run_id) == ETL_USERS | {"max": False, "mia": True}
