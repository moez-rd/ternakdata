"""Service accounts and their Ternakdata tokens, with authentication off (no IdP).

A request without a token is the local admin then; one with a token is still checked,
and acts as its service account.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.service_accounts.models import ServiceAccountToken
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, FakeQueryEngine, give, make_table

pytestmark = pytest.mark.anyio

ACCOUNTS = "/api/v1/projects/@sales/service-accounts"
IN_FINANCE = "/api/v1/projects/@finance/service-accounts"
MEMBERS = "/api/v1/projects/@sales/members"


@pytest.fixture(autouse=True)
async def projects(client: httpx.AsyncClient) -> None:
    for name in ("sales", "finance"):
        await client.post("/api/v1/projects", json={"display_name": name})


async def create_account(
    client: httpx.AsyncClient, name: str = "dashboard", accounts: str = ACCOUNTS
) -> str:
    response = await client.post(accounts, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def create_token(client: httpx.AsyncClient, account_id: str, **body: Any) -> dict[str, Any]:
    response = await client.post(f"{ACCOUNTS}/{account_id}/tokens", json={"name": "prod"} | body)
    assert response.status_code == 201, response.text
    return response.json()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


# --- Managing them ---------------------------------------------------------------------


async def test_create_list_rename_and_delete(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)
    assert len(account_id) == 12

    listed = (await client.get(ACCOUNTS)).json()
    assert [(a["id"], a["name"]) for a in listed] == [(account_id, "dashboard")]
    renamed = await client.patch(f"{ACCOUNTS}/{account_id}", json={"name": "bi"})
    assert renamed.status_code == 422
    renamed = await client.patch(f"{ACCOUNTS}/{account_id}", json={"name": "sales-bi"})
    assert (renamed.json()["id"], renamed.json()["name"]) == (account_id, "sales-bi")
    assert (await client.delete(f"{ACCOUNTS}/{account_id}")).status_code == 204
    assert (await client.get(ACCOUNTS)).json() == []
    assert (await client.get(f"{ACCOUNTS}/{account_id}")).status_code == 404


async def test_names_are_unique_in_a_project(client: httpx.AsyncClient) -> None:
    await create_account(client)
    other = await create_account(client, "other")

    for taken in (
        await client.post(ACCOUNTS, json={"name": "dashboard"}),
        await client.patch(f"{ACCOUNTS}/{other}", json={"name": "dashboard"}),
    ):
        assert (taken.status_code, taken.json()["field"]) == (409, "name")
    # Another project may use the name too.
    await create_account(client, accounts=IN_FINANCE)


async def test_is_found_only_in_its_project(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)

    assert (await client.get(IN_FINANCE)).json() == []
    for response in (
        await client.get(f"{IN_FINANCE}/{account_id}"),
        await client.patch(f"{IN_FINANCE}/{account_id}", json={"name": "mine"}),
        await client.delete(f"{IN_FINANCE}/{account_id}"),
        await client.get(f"{IN_FINANCE}/{account_id}/tokens"),
        await client.post(f"{IN_FINANCE}/{account_id}/tokens", json={"name": "x"}),
    ):
        assert response.status_code == 404


@pytest.mark.parametrize("name", ["ab", "Finance", "finance_bi", "-finance", "finance-"])
async def test_invalid_name_is_rejected(client: httpx.AsyncClient, name: str) -> None:
    assert (await client.post(ACCOUNTS, json={"name": name})).status_code == 422


async def test_no_subject_at_the_idp(client: httpx.AsyncClient) -> None:
    # They call with tdk_ tokens only: the IdP's tokens are not accepted.
    response = await client.post(ACCOUNTS, json={"name": "agent", "subject": "abc"})

    assert response.status_code == 422


async def test_people_are_not_service_accounts(client: httpx.AsyncClient) -> None:
    person = (await client.post("/api/v1/users", json={"email": "pat@example.com"})).json()
    account_id = await create_account(client)

    assert (await client.get(f"{ACCOUNTS}/{person['id'][-12:]}")).status_code == 404
    assert [u["email"] for u in (await client.get("/api/v1/users")).json()] == ["pat@example.com"]
    [member] = (await client.get(MEMBERS)).json()
    assert member["service_account"]["id"] == account_id
    user = f"/api/v1/users/{member['user_id']}"
    assert (await client.delete(user)).status_code == 404
    assert (await client.patch(user, json={"is_platform_admin": True})).status_code == 404


async def test_is_a_member_of_its_project_as_long_as_it_exists(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)

    [member] = (await client.get(MEMBERS)).json()
    assert (member["role"], member["email"]) == ("member", None)
    assert member["service_account"]["name"] == "dashboard"
    assert member["service_account"]["project"]["display_name"] == "sales"
    path = f"{MEMBERS}/{member['user_id']}"
    assert (await client.patch(path, json={"role": "owner"})).status_code == 409
    assert (await client.delete(path)).status_code == 409

    await client.delete(f"{ACCOUNTS}/{account_id}")
    assert (await client.get(MEMBERS)).json() == []


async def test_give_and_take_use_permission(client: httpx.AsyncClient) -> None:
    """To people and service accounts of the project alike."""
    loader, ci = await create_account(client, "loader"), await create_account(client, "ci-bot")
    await client.post(MEMBERS, json={"email": "max@example.com"})
    ids = {
        m["email"] or m["service_account"]["id"]: m["user_id"]
        for m in (await client.get(MEMBERS)).json()
    }
    users = f"{ACCOUNTS}/{loader}/users"

    for member in ("max@example.com", ci):
        assert (await client.put(f"{users}/{ids[member]}")).status_code == 204
    listed = (await client.get(users)).json()
    assert {m["email"] or m["service_account"]["name"] for m in listed} == {
        "max@example.com",
        "ci-bot",
    }
    assert (await client.get(f"{ACCOUNTS}/{ci}/users")).json() == []

    assert (await client.delete(f"{users}/{ids['max@example.com']}")).status_code == 204
    # Deleting an account ends what it was given, and what was given on it.
    assert (await client.delete(f"{ACCOUNTS}/{ci}")).status_code == 204
    assert (await client.get(users)).json() == []
    assert (await client.put(f"{users}/{ids['max@example.com']}")).status_code == 204
    assert (await client.delete(f"{ACCOUNTS}/{loader}")).status_code == 204
    assert (await client.get(users)).status_code == 404


async def test_use_permission_stays_in_the_project(client: httpx.AsyncClient) -> None:
    loader = await create_account(client, "loader")
    await create_account(client, "other", IN_FINANCE)
    [other] = (await client.get("/api/v1/projects/@finance/members")).json()

    refused = await client.put(f"{ACCOUNTS}/{loader}/users/{other['user_id']}")
    assert refused.status_code == 404
    assert (await client.get(f"{IN_FINANCE}/{loader}/users")).status_code == 404


async def test_a_target_says_whether_its_caller_may_use_its_account(
    client: httpx.AsyncClient,
) -> None:
    loader, ci = await create_account(client, "loader"), await create_account(client, "ci-bot")
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "lab", "sql_name": "lab"}
    )
    transformations = "/api/v1/projects/@sales/transformations"
    created = await client.post(
        transformations,
        json={
            "display_name": "mart",
            "kind": "dbt",
            "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
            "catalog": "lab",
            "namespace": "mart",
            "run_as_id": loader,
        },
    )
    assert created.json()["use_permission"] is True
    mart = f"{transformations}/{created.json()['id']}"
    itself = bearer((await create_token(client, loader))["token"])
    bot = bearer((await create_token(client, ci))["token"])
    refresh = {"full_refresh": True}

    async def says(headers: dict[str, str]) -> bool:
        [listed] = (await client.get(transformations, headers=headers)).json()
        read = (await client.get(mart, headers=headers)).json()
        assert listed["use_permission"] is read["use_permission"]
        return read["use_permission"]

    assert await says(itself)
    assert not await says(bot)
    refused = await client.post(f"{mart}/runs", json=refresh, headers=bot)
    assert refused.status_code == 403
    assert refused.json()["detail"] == (
        "Only people who may use service account 'loader' can run Transformation 'mart' "
        "with other parameters"
    )
    [user_id] = [
        m["user_id"] for m in (await client.get(MEMBERS)).json() if m["service_account"]["id"] == ci
    ]
    await client.put(f"{ACCOUNTS}/{loader}/users/{user_id}")
    assert await says(bot)
    assert (await client.post(f"{mart}/runs", json=refresh, headers=bot)).status_code == 202


async def test_deleting_a_project_deletes_its_accounts(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    account_id = await create_account(client)
    token = (await create_token(client, account_id))["token"]
    kept = await create_account(client, accounts=IN_FINANCE)

    deleted = await client.delete("/api/v1/projects/@sales", params={"confirm_name": "sales"})

    assert deleted.status_code == 204, deleted.text
    assert (await client.get("/api/v1/me", headers=bearer(token))).status_code == 401
    left = await session.scalars(select(User.short_id).where(User.email.is_(None)))
    assert left.all() == [kept]


# --- Tokens ----------------------------------------------------------------------------


async def test_token_is_shown_once(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)

    created = await create_token(client, account_id)

    assert created["token"].startswith("tdk_")
    assert created["prefix"] == created["token"][:12]
    expires_at = datetime.fromisoformat(created["expires_at"])
    assert timedelta(days=89) < expires_at - datetime.now(UTC) <= timedelta(days=90)
    (listed,) = (await client.get(f"{ACCOUNTS}/{account_id}/tokens")).json()
    assert "token" not in listed
    assert listed["prefix"] == created["prefix"]


async def test_token_without_expiry(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)

    created = await create_token(client, account_id, expires_in_days=None)

    assert created["expires_at"] is None


@pytest.mark.parametrize("days", [0, 7, 1000])
async def test_other_lifetimes_are_rejected(client: httpx.AsyncClient, days: int) -> None:
    account_id = await create_account(client)

    response = await client.post(
        f"{ACCOUNTS}/{account_id}/tokens", json={"name": "x", "expires_in_days": days}
    )

    assert response.status_code == 422


async def test_token_acts_as_its_account(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)
    token = (await create_token(client, account_id))["token"]
    me = (await client.get("/api/v1/me", headers=bearer(token))).json()
    projects = (await client.get("/api/v1/projects", headers=bearer(token))).json()

    assert (me["username"], me["is_platform_admin"]) == ("dashboard", False)
    assert [p["display_name"] for p in projects] == ["sales"]
    # A member of its project at once: it calls the API there, but manages nothing.
    catalogs = await client.get("/api/v1/projects/@sales/catalogs", headers=bearer(token))
    assert catalogs.status_code == 200
    assert (await client.get(ACCOUNTS, headers=bearer(token))).status_code == 200
    mine = await client.get(f"{ACCOUNTS}/{account_id}/tokens", headers=bearer(token))
    assert mine.status_code == 403


async def test_token_calls_an_endpoint_of_another_projects_collection(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, query_engine: FakeQueryEngine
) -> None:
    account_id = await create_account(client, accounts=IN_FINANCE)
    created = await client.post(f"{IN_FINANCE}/{account_id}/tokens", json={"name": "prod"})
    token = created.json()["token"]
    lab = await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "lab", "sql_name": "lab"}
    )
    catalog_server.add_table(UUID(lab.json()["id"]), make_table(("s",), "t"))
    collection = "/api/v1/projects/@sales/collections/@partners"
    orders = "/api/v1/projects/@sales/endpoints/@orders"
    await client.post("/api/v1/projects/@sales/collections", json={"display_name": "partners"})
    reader = await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "reader"})
    await give(client, "reader", "read", "lab")
    endpoint = {
        "display_name": "orders",
        "run_as_id": reader.json()["id"],
        "sql": "SELECT 1 FROM lab.s.t",
    }
    await client.post("/api/v1/projects/@sales/endpoints", json=endpoint)
    await client.put(f"{collection}/endpoints/@orders")
    added = await client.post(f"{collection}/consumers", json={"service_account": account_id})
    assert added.status_code == 201, added.text
    account = added.json()["service_account"]
    assert (account["id"], account["name"]) == (account_id, "dashboard")
    assert account["project"]["display_name"] == "finance"
    assert (await client.get(f"{collection}/consumers")).json() == [added.json()]

    shared = (await client.get("/api/v1/collections", headers=bearer(token))).json()
    data = await client.get(f"{orders}/data", headers=bearer(token))
    query = await client.get(orders, headers=bearer(token))
    account_path = f"{IN_FINANCE}/{account_id}"
    await client.patch(account_path, json={"enabled": False})
    refused = await client.get(f"{orders}/data", headers=bearer(token))
    await client.patch(account_path, json={"enabled": True})
    again = await client.get(f"{orders}/data", headers=bearer(token))

    assert [(s["project"]["display_name"], s["display_name"]) for s in shared] == [
        ("sales", "partners")
    ]
    assert [e["display_name"] for e in shared[0]["endpoints"]] == ["orders"]
    assert "sql" not in shared[0]["endpoints"][0]
    assert data.status_code == 200, data.text
    assert (refused.status_code, again.status_code) == (401, 200)
    # A consumer, not a member: the endpoint's query stays hidden.
    assert query.status_code == 404
    detail = (await client.get(f"{IN_FINANCE}/{account_id}")).json()
    [access] = detail["collections"]
    assert access == {
        "project": shared[0]["project"],
        "collection": {"id": shared[0]["id"], "display_name": "partners"},
    }

    await client.delete(f"{IN_FINANCE}/{account_id}")
    assert (await client.get(f"{collection}/consumers")).json() == []


async def test_revoked_token_is_refused_at_once(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)
    created = await create_token(client, account_id)
    assert (await client.get("/api/v1/me", headers=bearer(created["token"]))).status_code == 200

    revoked = await client.delete(f"{ACCOUNTS}/{account_id}/tokens/{created['id']}")

    assert revoked.status_code == 204
    response = await client.get("/api/v1/me", headers=bearer(created["token"]))
    assert response.status_code == 401
    (listed,) = (await client.get(f"{ACCOUNTS}/{account_id}/tokens")).json()
    assert listed["revoked_at"] is not None


async def test_disabled_account_is_refused_until_enabled(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    account_id = await create_account(client)
    tokens = {n: await create_token(client, account_id, name=n) for n in ("a", "b", "old", "gone")}
    await client.delete(f"{ACCOUNTS}/{account_id}/tokens/{tokens['gone']['id']}")
    await session.execute(
        update(ServiceAccountToken)
        .where(ServiceAccountToken.name == "old")
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )

    async def answers() -> dict[str, int]:
        return {
            name: (await client.get("/api/v1/me", headers=bearer(t["token"]))).status_code
            for name, t in tokens.items()
        }

    disabled = await client.patch(f"{ACCOUNTS}/{account_id}", json={"enabled": False})

    assert (disabled.status_code, disabled.json()["enabled"]) == (200, False)
    assert disabled.json()["name"] == "dashboard"
    assert set((await answers()).values()) == {401}
    [listed] = (await client.get(ACCOUNTS)).json()
    detail = (await client.get(f"{ACCOUNTS}/{account_id}")).json()
    assert (listed["enabled"], detail["enabled"]) == (False, False)
    # Renaming it leaves it disabled.
    renamed = await client.patch(f"{ACCOUNTS}/{account_id}", json={"name": "sales-bi"})
    assert renamed.json()["enabled"] is False

    await client.patch(f"{ACCOUNTS}/{account_id}", json={"enabled": True})
    assert await answers() == {"a": 200, "b": 200, "old": 401, "gone": 401}


async def test_expired_token_is_refused(client: httpx.AsyncClient, session: AsyncSession) -> None:
    account_id = await create_account(client)
    created = await create_token(client, account_id)
    await session.execute(
        update(ServiceAccountToken).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )

    response = await client.get("/api/v1/me", headers=bearer(created["token"]))

    assert response.status_code == 401


async def test_unknown_token_is_refused(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/me", headers=bearer("tdk_not-a-real-token"))

    assert response.status_code == 401


async def test_deleting_the_account_kills_its_tokens(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)
    token = (await create_token(client, account_id))["token"]

    await client.delete(f"{ACCOUNTS}/{account_id}")

    assert (await client.get("/api/v1/me", headers=bearer(token))).status_code == 401


async def test_last_use_is_recorded(client: httpx.AsyncClient) -> None:
    account_id = await create_account(client)
    created = await create_token(client, account_id)
    assert created["last_used_at"] is None

    await client.get("/api/v1/me", headers=bearer(created["token"]))

    (listed,) = (await client.get(f"{ACCOUNTS}/{account_id}/tokens")).json()
    assert listed["last_used_at"] is not None


async def test_other_bearer_tokens_are_ignored_without_an_idp(client: httpx.AsyncClient) -> None:
    # Not one of ours, and there is no IdP to check it: the local user, as without a token.
    me = (await client.get("/api/v1/me", headers=bearer("eyJhbGciOi.x.y"))).json()

    assert me["is_platform_admin"] is True


async def test_mcp_with_a_token_acts_as_its_account(
    app: FastAPI, client: httpx.AsyncClient
) -> None:
    account_id = await create_account(client)
    token = (await create_token(client, account_id))["token"]
    client.base_url = httpx.URL("http://127.0.0.1")  # the MCP server only answers locally
    headers = {
        "Accept": "application/json, text/event-stream",
        "Host": "127.0.0.1:8000",
        "Authorization": f"Bearer {token}",
    }
    call = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "list_projects", "arguments": {}},
    }

    async with app.state.mcp_server.session_manager.run():
        response = await client.post("/mcp", json=call, headers=headers)
        refused = await client.post("/mcp", json=call, headers=headers | bearer("tdk_x"))

    # Unlike the local admin, it sees only its own project.
    [project] = response.json()["result"]["structuredContent"]["result"]
    assert project["display_name"] == "sales"
    assert refused.status_code == 401
