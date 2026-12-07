from datetime import timedelta

import httpx
import pytest
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.orchestrators.models import Orchestrator

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def none_yet(session: AsyncSession) -> None:
    """Without the orchestrators of the database the tests run on (the test's
    transaction is rolled back)."""
    await session.execute(delete(Orchestrator))


async def test_none_running(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/orchestrators")
    assert response.status_code == 200
    assert response.json() == []


async def test_only_those_seen_lately(client: httpx.AsyncClient, session: AsyncSession) -> None:
    session.add_all(
        [
            Orchestrator(worker_id="here-1", max_concurrent_runs=4),
            Orchestrator(
                worker_id="gone-2",
                max_concurrent_runs=4,
                seen_at=func.now() - timedelta(minutes=1),
            ),
        ]
    )
    await session.flush()

    response = await client.get("/api/v1/orchestrators")
    assert [o["worker_id"] for o in response.json()] == ["here-1"]
    assert response.json()[0]["max_concurrent_runs"] == 4
