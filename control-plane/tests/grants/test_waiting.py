"""Changes of grants while the catalog server is down: kept, applied later, and no new token
for whoever loses access meanwhile."""

from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.runs.models import RunStatus
from tests.conftest import FakeOrchestrator, apply_waiting, make_table
from tests.grants.conftest import GRANTS, PROJECT, Lab, allows

pytestmark = pytest.mark.anyio

WAITING = f"{GRANTS}/waiting"
ORDERS = "SELECT * FROM lab.ops.orders"
REDUCED = (
    "access of service account 'etl' was reduced, and the catalog server does not have that yet"
)


async def waiting(lab: Lab) -> list[list[dict[str, Any]]]:
    """Who loses access by each change that waits."""
    answer = await lab.client.get(WAITING)
    assert answer.status_code == 200, answer.text
    return [change["losing"] for change in answer.json()]


async def take(lab: Lab, grant: dict[str, Any]) -> None:
    """Takes the grant away while the catalog server is down."""
    lab.server.fail = True
    taken = await lab.client.delete(f"{GRANTS}/{grant['id']}")
    lab.server.fail = False
    assert taken.status_code == 202, taken.text


@pytest.fixture
async def etl(lab: Lab) -> dict[str, str]:
    """The headers of a request of service account etl."""
    tokens = f"{PROJECT}/service-accounts/{lab.receivers['service_account']['id']}/tokens"
    token = (await lab.client.post(tokens, json={"name": "laptop"})).json()["token"]
    return {"Authorization": f"Bearer {token}"}


async def query(lab: Lab, headers: dict[str, str] | None = None) -> httpx.Response:
    return await lab.client.post(f"{PROJECT}/query", json={"sql": ORDERS}, headers=headers)


async def test_a_grant_given_while_down_works_later_and_holds_nobody_back(
    lab: Lab, etl: dict[str, str], session: AsyncSession
) -> None:
    await lab.give("lab.ops.orders")
    lab.server.fail = True
    given = await lab.put("lab.raw", "write")
    lab.server.fail = False

    assert given.status_code == 202, given.text
    assert given.json()["state"] == "not_applied"
    assert [g["state"] for g in await lab.grants()] == ["applied", "not_applied"]
    assert await waiting(lab) == [[]]
    # It goes on with what it had.
    assert (await query(lab, etl)).status_code == 200
    who = await lab.signed_in()
    assert not allows(lambda: who.read(lab.id, ("raw",), "events"))

    assert await apply_waiting(session, lab.server)

    who.write(lab.id, ("raw",), "events")
    assert [g["state"] for g in await lab.grants()] == ["applied", "applied"]
    assert await waiting(lab) == []


@pytest.mark.parametrize("change", ["take", "lower"])
async def test_who_loses_access_queries_again_once_that_is_applied(
    lab: Lab, etl: dict[str, str], session: AsyncSession, change: str
) -> None:
    grant = await lab.give("lab.ops", "write")
    if change == "take":
        await take(lab, grant)
    else:
        lab.server.fail = True
        assert (await lab.put("lab.ops", "read")).status_code == 202
        lab.server.fail = False
    # The catalog server still gives it.
    who = await lab.signed_in()
    who.write(lab.id, ("ops",), "orders")

    refused = await query(lab, etl)

    assert refused.status_code == 502
    assert refused.json()["detail"].startswith("Your access was reduced")
    assert await waiting(lab) == [[lab.receivers["service_account"] | {"name": "etl"}]]
    # Someone else goes on.
    assert (await query(lab)).status_code == 200

    assert await apply_waiting(session, lab.server)

    assert not allows(lambda: who.write(lab.id, ("ops",), "orders"))
    assert (await query(lab, etl)).status_code == (200 if change == "lower" else 400)
    assert await waiting(lab) == []


async def test_what_runs_as_an_account_that_loses_access_waits_too(
    lab: Lab, session: AsyncSession, orchestrator: FakeOrchestrator
) -> None:
    grant = await lab.give("lab", "write")
    extra = await lab.give("lab.raw", "write")
    endpoint = {"display_name": "orders", "sql": ORDERS, "run_as_id": "@etl"}
    assert (await lab.client.post(f"{PROJECT}/endpoints", json=endpoint)).status_code == 201
    body = {
        "display_name": "nightly",
        "kind": "dbt",
        "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
        "catalog": "lab",
        "namespace": "ops",
        "run_as_id": "@etl",
    }
    created = await lab.client.post(f"{PROJECT}/transformations", json=body)
    assert created.status_code == 201, created.text

    async def start() -> str:
        queued = await lab.client.post(f"{PROJECT}/transformations/@nightly/runs", json={})
        await orchestrator.claim(queued.json()["id"])
        return queued.json()["id"]

    async def renew(token: str) -> httpx.Response:
        form = {
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:access_token",
        }
        return await lab.client.post("/oauth/token", data=form)

    running = await start()
    token = (await orchestrator.spec(running)).json()["spec"]["auth"]["token"]
    assert (await renew(token)).status_code == 200

    # It could still write its namespace: any loss holds it back.
    await take(lab, extra)

    renewed = await renew(token)
    assert (renewed.status_code, renewed.json()["error"]) == (400, "invalid_grant")
    assert "was reduced" in renewed.json()["error_description"]
    await orchestrator.finish(running, RunStatus.FAILED)
    later = await start()
    refused = await orchestrator.spec(later)
    assert refused.status_code == 422
    assert REDUCED in refused.json()["detail"]
    called = await lab.client.get(f"{PROJECT}/endpoints/@orders/data")
    assert called.status_code == 409, called.text
    assert REDUCED in called.json()["detail"]

    assert await apply_waiting(session, lab.server)

    assert (await orchestrator.spec(later)).status_code == 200
    assert (await lab.client.get(f"{PROJECT}/endpoints/@orders/data")).status_code == 200
    assert [g["id"] for g in await lab.grants()] == [grant["id"]]


@pytest.mark.parametrize("last", ["given", "taken"])
async def test_the_last_state_asked_for_wins(lab: Lab, session: AsyncSession, last: str) -> None:
    grant = await lab.give("lab.ops")
    lab.server.fail = True
    for _ in range(2):
        assert (await lab.client.delete(f"{GRANTS}/{grant['id']}")).status_code == 202
        given = await lab.put("lab.ops")
        assert given.status_code == 202, given.text
        grant = given.json()
    if last == "taken":
        assert (await lab.client.delete(f"{GRANTS}/{grant['id']}")).status_code == 202
    lab.server.fail = False

    assert await apply_waiting(session, lab.server)

    who = await lab.signed_in()
    assert allows(lambda: who.read(lab.id, ("ops",), "orders")) == (last == "given")
    assert [g["state"] for g in await lab.grants()] == ["applied"] * (last == "given")
    assert await waiting(lab) == []


async def test_what_is_given_while_a_loss_waits_is_kept(lab: Lab, session: AsyncSession) -> None:
    """Applying the loss takes everything from the account, and gives back what it has then."""
    await take(lab, await lab.give("lab.ops", "write"))
    await lab.give("lab.raw", "write")

    assert await apply_waiting(session, lab.server)

    who = await lab.signed_in()
    who.write(lab.id, ("raw",), "events")
    assert not allows(lambda: who.read(lab.id, ("ops",), "orders"))


async def test_a_namespace_that_write_is_given_on_is_made_later(
    lab: Lab, session: AsyncSession
) -> None:
    lab.server.fail = True
    for namespace in (["marts"], ["gone"], ["ops"], ["no-name"], ["missing", "inner"]):
        given = await lab.put({"catalog": "lab", "namespace": namespace}, "write")
        assert given.status_code == 202, given.text
    (gone,) = (g for g in await lab.grants() if g["object"]["namespace"] == ["gone"])
    assert (await lab.client.delete(f"{GRANTS}/{gone['id']}")).status_code == 202
    lab.server.fail = False

    assert await apply_waiting(session, lab.server)

    assert set(lab.server.contents[lab.id]) == {("ops",), ("raw",), ("marts",)}
    (await lab.signed_in()).create_table(lab.id, make_table(("marts",)))
    states = {".".join(g["object"]["namespace"]): g["state"] for g in await lab.grants()}
    assert states == {
        "marts": "applied",
        "ops": "applied",
        "no-name": "waiting_for_object",
        "missing.inner": "waiting_for_object",
    }


async def test_a_change_waits_no_longer_than_its_catalog(lab: Lab, session: AsyncSession) -> None:
    await take(lab, await lab.give("lab.ops", "write"))
    assert (
        await lab.client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})
    ).status_code == 204

    assert await apply_waiting(session, lab.server)
    assert await waiting(lab) == []


async def test_only_owners_see_what_waits(lab: Lab, etl: dict[str, str]) -> None:
    assert (await lab.client.get(WAITING, headers=etl)).status_code == 403
