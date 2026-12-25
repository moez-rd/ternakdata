"""What a restored platform does not go on with. That people and their agents are signed out
is in oauth/test_flow.py."""

from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.issuer.service import InvalidTokenError, Issuer
from control_plane.restore import end_what_ran
from control_plane.runs.models import Run, RunStatus
from tests.conftest import FakeOrchestrator

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
RUNS = f"{PROJECT}/jobs/@nightly/runs"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales, with the service account etl and the job nightly, which retries."""
    for path, body in (
        ("/api/v1/projects", {"display_name": "sales"}),
        (f"{PROJECT}/service-accounts", {"name": "etl"}),
        (f"{PROJECT}/catalogs", {"display_name": "lab", "sql_name": "lab"}),
        (
            f"{PROJECT}/transformations",
            {
                "display_name": "mart",
                "kind": "dbt",
                "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
                "catalog": "lab",
                "namespace": "mart",
                "run_as_id": "@etl",
            },
        ),
        (
            f"{PROJECT}/jobs",
            {
                "display_name": "nightly",
                "target": {"kind": "transformation", "id": "@mart"},
                "triggers": [],
                "retries": 2,
            },
        ),
    ):
        created = await client.post(path, json=body)
        assert created.status_code == 201, created.text


async def restore(session: AsyncSession, *, revoke_tokens: bool = False) -> list[str]:
    done = await end_what_ran(session, revoke_tokens=revoke_tokens)
    # What is read next comes from the database, not from this session's memory.
    session.expunge_all()
    return done


async def test_runs_that_waited_or_ran_are_cancelled_without_a_retry(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, session: AsyncSession
) -> None:
    failed = (await client.post(RUNS)).json()["id"]
    await orchestrator.claim(failed)
    await orchestrator.finish(failed, RunStatus.FAILED, error="No such model")
    running = (await client.post(RUNS)).json()["id"]
    await orchestrator.claim(running)
    waiting = (await client.post(RUNS)).json()["id"]

    done = await restore(session)

    assert "Runs cancelled, which waited or ran: 2" in done
    listed: list[dict[str, Any]] = (await client.get(RUNS)).json()
    assert [(run["id"], run["status"]) for run in listed] == [
        (waiting, "cancelled"),
        (running, "cancelled"),
        (failed, "failed"),
    ]
    assert all(run["finished_at"] for run in listed)
    # Nothing is left that the orchestrator would claim, or find lost.
    active = select(func.count()).where(
        Run.status.in_(["queued", "running"]) | Run.lease_expires_at.is_not(None)
    )
    assert await session.scalar(active.where(Run.id != failed)) == 0
    assert (await client.post(RUNS)).status_code == 202


async def test_service_account_tokens_are_revoked_only_when_asked(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    (etl,) = (await client.get(f"{PROJECT}/service-accounts")).json()
    tokens = f"{PROJECT}/service-accounts/{etl['id']}/tokens"
    early, token = [
        (await client.post(tokens, json={"name": name})).json() for name in ("early", "late")
    ]
    await client.delete(f"{tokens}/{early['id']}")

    async def revoked_at() -> dict[str, str | None]:
        return {t["name"]: t["revoked_at"] for t in (await client.get(tokens)).json()}

    async def status() -> int:
        headers = {"Authorization": f"Bearer {token['token']}"}
        return (await client.get("/api/v1/me", headers=headers)).status_code

    before = await revoked_at()

    await restore(session)
    assert (await status(), await revoked_at()) == (200, before)

    done = await restore(session, revoke_tokens=True)
    assert "Service account tokens revoked: 1" in done
    after = await revoked_at()
    assert (await status(), after["early"]) == (401, before["early"])
    assert after["late"] is not None


async def test_tokens_that_the_issuer_signed_before_no_longer_count(
    issuer: Issuer, session: AsyncSession
) -> None:
    def token() -> str:
        return issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=10)).value

    old = token()
    assert issuer.verify(old, "lakekeeper")["sub"] == "ternakdata"

    await restore(session)
    # As the control plane does when it starts.
    await issuer.keys.refresh()

    with pytest.raises(InvalidTokenError):
        issuer.verify(old, "lakekeeper")
    assert issuer.verify(token(), "lakekeeper")["sub"] == "ternakdata"
