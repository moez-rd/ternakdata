"""Signing agents in to the MCP server: the authorization server, end to end, as an MCP
client and a browser would go through it."""

from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.oidc import OidcClient
from control_plane.oauth.models import OAuthToken
from control_plane.oauth.tokens import code_challenge
from control_plane.restore import end_what_ran
from tests.auth.test_login import log_in, query
from tests.conftest import FakeClientDocuments
from tests.fake_idp import BOB, CONFIG, FakeIdp
from tests.naming import NamingTransport

pytestmark = pytest.mark.anyio

# The address the agent was given: its tokens are bound to it.
BASE = "http://127.0.0.1:8000"
MCP = f"{BASE}/mcp"
CLIENT_ID = "https://agent.example/oauth/client.json"
# The agent listens on a port it picked: registered without one.
REDIRECT = "http://127.0.0.1:33418/callback"
VERIFIER = "a-long-random-pkce-verifier-of-the-agent-0123456789"
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


@pytest.fixture
def idp() -> FakeIdp:
    return FakeIdp()


@pytest.fixture
def authenticator(idp: FakeIdp) -> Authenticator:
    """Authentication on, against the fake IdP. Alice is the platform admin."""
    return Authenticator(
        OidcClient(CONFIG, httpx.AsyncClient(transport=idp.transport)),
        timedelta(hours=1),
        platform_admins=frozenset({"alice@example.com"}),
    )


@pytest.fixture
async def browser(app: FastAPI) -> AsyncGenerator[httpx.AsyncClient]:
    """The browser of the person using the agent. The agent's own calls (token, MCP) go
    through it too: they carry no cookie that matters."""
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as client:
        yield client


@pytest.fixture
async def mcp(app: FastAPI) -> AsyncGenerator[None]:
    # Started by the app's lifespan, which the test client does not run. Once per test.
    async with app.state.mcp_server.session_manager.run():
        yield


@pytest.fixture(autouse=True)
def agent(client_documents: FakeClientDocuments) -> None:
    client_documents.publish(
        CLIENT_ID, client_name="Example Agent", redirect_uris=["http://127.0.0.1/callback"]
    )


def authorize_params(**overrides: str | None) -> dict[str, str]:
    params = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": REDIRECT,
        "state": "agent-state",
        "code_challenge": code_challenge(VERIFIER),
        "code_challenge_method": "S256",
        "resource": MCP,
        "scope": "mcp",
        **overrides,
    }
    return {k: v for k, v in params.items() if v is not None}


async def start(
    browser: httpx.AsyncClient,
    idp: FakeIdp,
    who: dict[str, Any] | None = None,
    **overrides: str | None,
) -> httpx.Response:
    """The agent opens /oauth/authorize; the person logs in first if they must. Returns
    where /oauth/authorize sends the browser once they are logged in."""
    response = await browser.get("/oauth/authorize", params=authorize_params(**overrides))
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    if location.startswith("/auth/login?"):
        next_url = query(location)["next"]
        logged_in = await log_in(browser, idp, next=next_url, **({"who": who} if who else {}))
        assert logged_in.headers["location"] == next_url
        response = await browser.get(next_url)
    return response


async def decide(browser: httpx.AsyncClient, response: httpx.Response, allow: bool = True) -> str:
    """Answers the consent page `response` leads to; returns where the browser goes next."""
    location = response.headers["location"]
    assert location.startswith("/console/authorize?request="), location
    request_id = query(location)["request"]
    decided = await browser.post(f"/api/v1/authorizations/{request_id}", json={"allow": allow})
    assert decided.status_code == 200, decided.text
    return decided.json()["redirect_to"]


async def trade_code(browser: httpx.AsyncClient, redirect_to: str, **form: str) -> httpx.Response:
    back = query(redirect_to)
    return await browser.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": CLIENT_ID,
            "code": back["code"],
            "redirect_uri": REDIRECT,
            "code_verifier": VERIFIER,
            "resource": MCP,
            **form,
        },
    )


async def sign_in(browser: httpx.AsyncClient, idp: FakeIdp) -> dict[str, Any]:
    """The whole flow, saying yes: returns the token response."""
    redirect_to = await decide(browser, await start(browser, idp))
    response = await trade_code(browser, redirect_to)
    assert response.status_code == 200, response.text
    return response.json()


async def list_projects(browser: httpx.AsyncClient, access_token: str) -> httpx.Response:
    return await browser.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "list_projects", "arguments": {}},
        },
        headers={**MCP_HEADERS, "Authorization": f"Bearer {access_token}"},
    )


async def refresh(browser: httpx.AsyncClient, refresh_token: str) -> httpx.Response:
    return await browser.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": refresh_token,
        },
    )


# --- Discovery ------------------------------------------------------------------------


async def test_metadata(browser: httpx.AsyncClient) -> None:
    metadata = (await browser.get("/.well-known/oauth-authorization-server")).json()

    assert metadata["issuer"] == BASE
    assert metadata["authorization_endpoint"] == f"{BASE}/oauth/authorize"
    assert metadata["token_endpoint"] == f"{BASE}/oauth/token"
    assert metadata["code_challenge_methods_supported"] == ["S256"]
    assert metadata["client_id_metadata_document_supported"] is True
    assert metadata["authorization_response_iss_parameter_supported"] is True
    assert metadata["token_endpoint_auth_methods_supported"] == ["none"]
    assert metadata["scopes_supported"] == ["mcp"]
    assert "registration_endpoint" not in metadata  # no dynamic client registration


async def test_lakekeeper_discovery_has_no_login(browser: httpx.AsyncClient) -> None:
    # Lakekeeper's UI logs in through the authorization endpoint of OIDC discovery: none.
    discovery = (await browser.get("/.well-known/openid-configuration")).json()

    assert "authorization_endpoint" not in discovery


# --- The flow -------------------------------------------------------------------------


async def test_agent_acts_as_the_person(
    browser: httpx.AsyncClient, idp: FakeIdp, mcp: None
) -> None:
    await log_in(browser, idp)
    await browser.post("/api/v1/projects", json={"display_name": "sales"})

    response = await start(browser, idp)
    request_id = query(response.headers["location"])["request"]
    shown = (await browser.get(f"/api/v1/authorizations/{request_id}")).json()
    redirect_to = await decide(browser, response)
    tokens = (await trade_code(browser, redirect_to)).json()
    called = await list_projects(browser, tokens["access_token"])

    assert (shown["client_name"], shown["registered"], shown["scope"]) == (
        "Example Agent",
        False,
        "mcp",
    )
    back = query(redirect_to)
    assert redirect_to.startswith(f"{REDIRECT}?")
    assert (back["state"], back["iss"]) == ("agent-state", BASE)
    assert tokens["access_token"].startswith("tdo_")
    assert tokens["refresh_token"].startswith("tdr_")
    assert (tokens["token_type"], tokens["expires_in"], tokens["scope"]) == ("Bearer", 3600, "mcp")
    assert called.status_code == 200, called.text
    projects = called.json()["result"]["structuredContent"]["result"]
    assert [p["display_name"] for p in projects] == ["sales"]


async def test_consent_is_remembered(browser: httpx.AsyncClient, idp: FakeIdp) -> None:
    await sign_in(browser, idp)

    again = await start(browser, idp, state="second")

    location = again.headers["location"]
    assert location.startswith(f"{REDIRECT}?")
    assert query(location)["state"] == "second"
    assert (await trade_code(browser, location)).status_code == 200
    forced = await start(browser, idp, prompt="consent")
    assert forced.headers["location"].startswith("/console/authorize?request=")


async def test_saying_no(browser: httpx.AsyncClient, idp: FakeIdp) -> None:
    redirect_to = await decide(browser, await start(browser, idp), allow=False)

    back = query(redirect_to)
    assert (back["error"], back["state"], back["iss"]) == ("access_denied", "agent-state", BASE)
    assert (await browser.get("/api/v1/connected-apps")).json() == []


async def test_consent_request_is_used_once(browser: httpx.AsyncClient, idp: FakeIdp) -> None:
    response = await start(browser, idp)
    request_id = query(response.headers["location"])["request"]
    await decide(browser, response)

    again = await browser.post(f"/api/v1/authorizations/{request_id}", json={"allow": True})

    assert again.status_code == 404


async def test_only_the_person_who_signed_in_decides(
    app: FastAPI, browser: httpx.AsyncClient, idp: FakeIdp
) -> None:
    await log_in(browser, idp)
    await browser.post("/api/v1/users", json={"email": "bob@example.com"})
    response = await start(browser, idp)
    request_id = query(response.headers["location"])["request"]
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as bobs:
        await log_in(bobs, idp, who=BOB)

        shown = await bobs.get(f"/api/v1/authorizations/{request_id}")
        decided = await bobs.post(f"/api/v1/authorizations/{request_id}", json={"allow": True})

    assert (shown.status_code, decided.status_code) == (404, 404)


# --- What /oauth/authorize refuses --------------------------------------------------------


def stuck(response: httpx.Response) -> str:
    """The error the console page shows, for a request the agent cannot be told about."""
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/console/authorize?error="), location
    return query(location)["error"]


async def test_unregistered_redirect_uri_stays_here(browser: httpx.AsyncClient) -> None:
    response = await browser.get(
        "/oauth/authorize", params=authorize_params(redirect_uri="https://evil.test/callback")
    )

    assert "has not registered" in stuck(response)


@pytest.mark.parametrize(
    "client_id",
    [
        "https://agent.example/unknown.json",  # 404
        "http://agent.example/oauth/client.json",  # not HTTPS
        "https://agent.example/",  # no path
        "0193d0a0-0000-7000-8000-000000000000",  # not a registered client
        "agent",
    ],
)
async def test_unknown_client_stays_here(browser: httpx.AsyncClient, client_id: str) -> None:
    response = await browser.get("/oauth/authorize", params=authorize_params(client_id=client_id))

    assert stuck(response)


@pytest.mark.parametrize(
    ("document", "error"),
    [
        ({"client_id": "https://agent.example/other.json"}, "another client_id"),
        ({"token_endpoint_auth_method": "client_secret_basic"}, "public clients"),
        ({"redirect_uris": []}, "no redirect_uris"),
        ({"redirect_uris": ["http://agent.example/callback"]}, "bad redirect URI"),
    ],
)
async def test_bad_metadata_document(
    browser: httpx.AsyncClient,
    client_documents: FakeClientDocuments,
    document: dict[str, Any],
    error: str,
) -> None:
    client_id = "https://agent.example/broken.json"
    client_documents.publish(client_id, redirect_uris=[REDIRECT])
    client_documents.documents[client_id].update(document)

    response = await browser.get("/oauth/authorize", params=authorize_params(client_id=client_id))

    assert error in stuck(response)


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"code_challenge": None}, "invalid_request"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"scope": "mcp admin"}, "invalid_scope"),
        ({"resource": "http://127.0.0.1:8000/api/v1"}, "invalid_target"),
    ],
)
async def test_bad_request_goes_back_to_the_agent(
    browser: httpx.AsyncClient, overrides: dict[str, str | None], error: str
) -> None:
    response = await browser.get("/oauth/authorize", params=authorize_params(**overrides))

    back = query(response.headers["location"])
    assert response.headers["location"].startswith(f"{REDIRECT}?")
    assert (back["error"], back["state"], back["iss"]) == (error, "agent-state", BASE)


async def test_resource_defaults_to_the_mcp_server(
    browser: httpx.AsyncClient, idp: FakeIdp
) -> None:
    redirect_to = await decide(browser, await start(browser, idp, resource=None))

    assert (await trade_code(browser, redirect_to, resource=MCP)).status_code == 200


# --- The token endpoint ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("form", "error"),
    [
        ({"code_verifier": "another-verifier-of-someone-who-stole-the-code-0123"}, "invalid_grant"),
        ({"client_id": "https://other.example/client.json"}, "invalid_grant"),
        ({"redirect_uri": "http://127.0.0.1:9999/callback"}, "invalid_grant"),
        ({"resource": "http://localhost:8000/mcp"}, "invalid_target"),
    ],
)
async def test_code_is_bound_to_its_request(
    browser: httpx.AsyncClient, idp: FakeIdp, form: dict[str, str], error: str
) -> None:
    redirect_to = await decide(browser, await start(browser, idp))

    refused = await trade_code(browser, redirect_to, **form)
    afterwards = await trade_code(browser, redirect_to)

    assert (refused.status_code, refused.json()["error"]) == (400, error)
    # Burnt by the failed try: a stolen code is worth one guess.
    assert afterwards.json()["error"] == "invalid_grant"


async def test_code_is_used_once(browser: httpx.AsyncClient, idp: FakeIdp) -> None:
    redirect_to = await decide(browser, await start(browser, idp))

    assert (await trade_code(browser, redirect_to)).status_code == 200
    again = await trade_code(browser, redirect_to)

    assert again.json()["error"] == "invalid_grant"


async def test_refresh_rotates(browser: httpx.AsyncClient, idp: FakeIdp, mcp: None) -> None:
    first = await sign_in(browser, idp)

    second = (await refresh(browser, first["refresh_token"])).json()

    assert second["refresh_token"] != first["refresh_token"]
    assert (await list_projects(browser, second["access_token"])).status_code == 200
    # The first access token stays valid until it expires.
    assert (await list_projects(browser, first["access_token"])).status_code == 200


async def test_refresh_token_used_twice_signs_the_app_out(
    browser: httpx.AsyncClient, idp: FakeIdp, mcp: None
) -> None:
    first = await sign_in(browser, idp)
    second = (await refresh(browser, first["refresh_token"])).json()

    reused = await refresh(browser, first["refresh_token"])

    assert reused.json()["error"] == "invalid_grant"
    assert (await list_projects(browser, second["access_token"])).status_code == 401
    assert (await refresh(browser, second["refresh_token"])).json()["error"] == "invalid_grant"


async def test_expired_tokens(
    browser: httpx.AsyncClient, idp: FakeIdp, session: AsyncSession, mcp: None
) -> None:
    tokens = await sign_in(browser, idp)
    await session.execute(update(OAuthToken).values(expires_at=datetime.now(UTC)))
    await session.commit()

    response = await list_projects(browser, tokens["access_token"])

    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["www-authenticate"]
    assert (await refresh(browser, tokens["refresh_token"])).json()["error"] == "invalid_grant"


async def test_access_token_counts_only_at_its_mcp_server(
    app: FastAPI, browser: httpx.AsyncClient, idp: FakeIdp, mcp: None
) -> None:
    tokens = await sign_in(browser, idp)
    bearer = {"Authorization": f"Bearer {tokens['access_token']}"}
    transport = NamingTransport(app)

    async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as other:
        elsewhere = await list_projects(other, tokens["access_token"])
    # A bearer token wins over the cookie, which is not retried.
    api = await browser.get("/api/v1/projects", headers=bearer)

    assert elsewhere.status_code == 401
    assert api.status_code == 401


# --- Connected apps -------------------------------------------------------------------


async def test_disconnecting_signs_the_agent_out(
    browser: httpx.AsyncClient, idp: FakeIdp, mcp: None
) -> None:
    tokens = await sign_in(browser, idp)
    (app_,) = (await browser.get("/api/v1/connected-apps")).json()

    assert (app_["client_id"], app_["client_name"]) == (CLIENT_ID, "Example Agent")
    assert app_["last_used_at"] is not None
    assert (await browser.delete(f"/api/v1/connected-apps/{app_['id']}")).status_code == 204
    assert (await list_projects(browser, tokens["access_token"])).status_code == 401
    assert (await refresh(browser, tokens["refresh_token"])).json()["error"] == "invalid_grant"
    # Its next sign-in asks again.
    again = await start(browser, idp)
    assert again.headers["location"].startswith("/console/authorize?request=")


async def test_removed_user_loses_their_agents(
    app: FastAPI, browser: httpx.AsyncClient, idp: FakeIdp, mcp: None
) -> None:
    await log_in(browser, idp)
    bob = (await browser.post("/api/v1/users", json={"email": "bob@example.com"})).json()
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as bobs:
        tokens = await decide(bobs, await start(bobs, idp, who=BOB))
        access = (await trade_code(bobs, tokens)).json()["access_token"]

        await browser.delete(f"/api/v1/users/{bob['id']}")

        assert (await list_projects(bobs, access)).status_code == 401


async def test_a_restore_signs_people_and_their_agents_out(
    browser: httpx.AsyncClient, idp: FakeIdp, session: AsyncSession, mcp: None
) -> None:
    tokens = await sign_in(browser, idp)
    code = (await start(browser, idp)).headers["location"]
    request = (await start(browser, idp, prompt="consent")).headers["location"]
    assert (await browser.get("/api/v1/me")).status_code == 200

    await end_what_ran(session, revoke_tokens=False)
    session.expunge_all()

    assert (await browser.get("/api/v1/me")).status_code == 401
    assert (await list_projects(browser, tokens["access_token"])).status_code == 401
    assert (await refresh(browser, tokens["refresh_token"])).json()["error"] == "invalid_grant"
    assert (await trade_code(browser, code)).json()["error"] == "invalid_grant"
    await log_in(browser, idp)
    asked = f"/api/v1/authorizations/{query(request)['request']}"
    assert (await browser.post(asked, json={"allow": True})).status_code == 404
    # The agent's next sign-in asks again: the consent may have been withdrawn since the backup.
    again = await start(browser, idp)
    assert again.headers["location"].startswith("/console/authorize?request=")


# --- Clients a platform admin registers ---------------------------------------------------


async def test_registered_client(browser: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(browser, idp)
    created = await browser.post(
        "/api/v1/mcp-clients", json={"name": "Desktop agent", "redirect_uris": [REDIRECT]}
    )
    assert created.status_code == 201, created.text
    client_id = created.json()["client_id"]

    response = await start(browser, idp, client_id=client_id)
    request_id = query(response.headers["location"])["request"]
    shown = (await browser.get(f"/api/v1/authorizations/{request_id}")).json()
    redirect_to = await decide(browser, response)
    tokens = await trade_code(browser, redirect_to, client_id=client_id)

    assert (shown["client_name"], shown["registered"]) == ("Desktop agent", True)
    assert tokens.status_code == 200
    assert (await browser.delete(f"/api/v1/mcp-clients/{client_id}")).status_code == 204
    assert (await browser.get("/api/v1/connected-apps")).json() == []
    gone = await browser.get("/oauth/authorize", params=authorize_params(client_id=client_id))
    assert stuck(gone) == "This app is not registered here"


@pytest.mark.parametrize(
    "uri",
    [
        "http://agent.example/callback",  # plain HTTP off loopback
        "javascript:alert(1)",
        "https://agent.example/callback#fragment",
        "callback",
    ],
)
async def test_registered_client_redirect_uris_are_checked(
    browser: httpx.AsyncClient, idp: FakeIdp, uri: str
) -> None:
    await log_in(browser, idp)

    response = await browser.post("/api/v1/mcp-clients", json={"name": "x", "redirect_uris": [uri]})

    assert response.status_code == 422


async def test_only_platform_admins_register_clients(
    app: FastAPI, browser: httpx.AsyncClient, idp: FakeIdp
) -> None:
    await log_in(browser, idp)
    await browser.post("/api/v1/users", json={"email": "bob@example.com"})
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url=BASE) as bobs:
        await log_in(bobs, idp, who=BOB)

        listed = await bobs.get("/api/v1/mcp-clients")
        created = await bobs.post(
            "/api/v1/mcp-clients", json={"name": "x", "redirect_uris": [REDIRECT]}
        )

    assert (listed.status_code, created.status_code) == (403, 403)
