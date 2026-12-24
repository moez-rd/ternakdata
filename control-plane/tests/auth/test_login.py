"""The console login, the API and the MCP server with an IdP configured."""

from collections.abc import AsyncGenerator, Mapping
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi import FastAPI

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.oidc import OidcClient
from control_plane.auth.router import LOGIN_COOKIE
from control_plane.auth.sessions import SESSION_COOKIE
from control_plane.oauth.protocol import RESOURCE_METADATA_PATH
from tests.fake_idp import ALICE, BOB, CONFIG, ISSUER, FakeIdp
from tests.naming import NamingTransport

pytestmark = pytest.mark.anyio


@pytest.fixture
def idp() -> FakeIdp:
    return FakeIdp()


@pytest.fixture
def authenticator(idp: FakeIdp) -> Authenticator:
    """Overrides conftest's: authentication on, against the fake IdP. Alice is the admin."""
    return Authenticator(
        OidcClient(CONFIG, httpx.AsyncClient(transport=idp.transport)),
        timedelta(hours=1),
        platform_admins=frozenset({"alice@example.com"}),
    )


async def log_in(
    client: httpx.AsyncClient,
    idp: FakeIdp,
    next: str = "/console/p/sales",
    who: Mapping[str, object] = ALICE,
    **claims: object,
) -> httpx.Response:
    """Goes through the whole login, as a browser would; returns the callback's response."""
    start = await client.get("/auth/login", params={"next": next})
    assert start.status_code == 302
    code = idp.login(start.headers["location"], {**who, **claims})
    state = query(start.headers["location"])["state"]
    return await client.get("/auth/callback", params={"code": code, "state": state})


@pytest.fixture
async def alice(app: FastAPI, idp: FakeIdp) -> AsyncGenerator[httpx.AsyncClient]:
    """A browser of its own, logged in as Alice, the platform admin."""
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as browser:
        await log_in(browser, idp)
        yield browser


def query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


LOGIN_PAGE = "http://test/console/login"


def lands_on_login_page(response: httpx.Response) -> str:
    """The sign-in page's `state` (why it is shown), where `response` leads the browser:
    straight there, or through the IdP's logout, which passes `state` on."""
    assert response.status_code == 303
    location = response.headers["location"]
    if location.startswith(f"{ISSUER}/protocol/openid-connect/logout?"):
        params = query(location)
        assert params["post_logout_redirect_uri"] == LOGIN_PAGE
        assert params["id_token_hint"]
        return params["state"]
    assert location.startswith(f"{LOGIN_PAGE}?")
    return query(location)["state"]


async def test_login_redirects_to_the_idp(client: httpx.AsyncClient) -> None:
    response = await client.get("/auth/login")

    location = response.headers["location"]
    assert location.startswith(f"{ISSUER}/protocol/openid-connect/auth?")
    params = query(location)
    assert params["redirect_uri"] == "http://test/auth/callback"
    assert params["scope"] == "openid profile email"
    assert params["code_challenge_method"] == "S256"
    # So a person can switch accounts at the IdP.
    assert params["prompt"] == "select_account"
    assert LOGIN_COOKIE in response.cookies


async def test_full_login(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    response = await log_in(client, idp)

    assert response.status_code == 303
    assert response.headers["location"] == "/console/p/sales"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    me = (await client.get("/api/v1/me")).json()
    assert me.pop("user_id")
    assert me == {
        "username": "alice",
        "display_name": "Alice Analyst",
        "email": "alice@example.com",
        "picture": None,
        "groups": ["analysts"],
        "is_platform_admin": True,
        "auth_enabled": True,
    }


async def test_login_does_not_redirect_to_other_sites(
    client: httpx.AsyncClient, idp: FakeIdp
) -> None:
    for target in ("https://evil.test/", "//evil.test/", "/\\evil.test"):
        response = await log_in(client, idp, next=target)
        assert response.headers["location"] == "/console/"


async def test_callback_with_wrong_state(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    start = await client.get("/auth/login")
    code = idp.login(start.headers["location"])

    response = await client.get("/auth/callback", params={"code": code, "state": "forged"})

    assert lands_on_login_page(response) == "expired"
    assert SESSION_COOKIE not in client.cookies


async def test_callback_without_login_cookie(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    start = await client.get("/auth/login")
    code = idp.login(start.headers["location"])
    client.cookies.clear()

    response = await client.get(
        "/auth/callback", params={"code": code, "state": query(start.headers["location"])["state"]}
    )

    assert lands_on_login_page(response) == "expired"


async def test_callback_with_idp_error(client: httpx.AsyncClient) -> None:
    await client.get("/auth/login")

    cancelled = await client.get(
        "/auth/callback",
        params={"error": "access_denied", "error_description": "<b>User cancelled</b>"},
    )
    failed = await client.get("/auth/callback", params={"error": "server_error"})

    assert lands_on_login_page(cancelled) == "cancelled"
    # The IdP's words go to the log, not into the page's address.
    assert "User" not in cancelled.headers["location"]
    assert lands_on_login_page(failed) == "failed"


async def test_code_can_be_used_once(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    start = await client.get("/auth/login")
    code = idp.login(start.headers["location"])
    params = {"code": code, "state": query(start.headers["location"])["state"]}
    login_cookie = client.cookies[LOGIN_COOKIE]
    await client.get("/auth/callback", params=params)
    client.cookies.set(LOGIN_COOKIE, login_cookie)

    response = await client.get("/auth/callback", params=params)

    assert lands_on_login_page(response) == "failed"


async def test_logout(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(client, idp)

    response = await client.post("/auth/logout")

    # Through the IdP's logout, then to the sign-in page, which says they signed out.
    assert response.headers["location"].startswith(f"{ISSUER}/protocol/openid-connect/logout?")
    assert lands_on_login_page(response) == "signed-out"
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_idp_like_google(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    """No end_session_endpoint and no groups claim: login and logout still work."""
    idp.ends_sessions = False
    await log_in(client, idp, groups=None, preferred_username=None)

    me = (await client.get("/api/v1/me")).json()
    response = await client.post("/auth/logout")

    assert (me["email"], me["groups"]) == ("alice@example.com", [])
    # Only our session ends: straight to the sign-in page.
    assert response.headers["location"] == f"{LOGIN_PAGE}?state=signed-out"
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_session_cookie_from_before_logout_is_dead(
    client: httpx.AsyncClient, idp: FakeIdp
) -> None:
    await log_in(client, idp)
    stolen = client.cookies[SESSION_COOKIE]
    await client.post("/auth/logout")

    client.cookies.set(SESSION_COOKIE, stolen)

    assert (await client.get("/api/v1/me")).status_code == 401


@pytest.mark.parametrize("path", ["projects", "version"])
async def test_api_needs_a_login(client: httpx.AsyncClient, path: str) -> None:
    response = await client.get(f"/api/v1/{path}")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("audience", ["ternakdata-api", CONFIG.client_id])
async def test_idp_tokens_are_not_accepted(
    client: httpx.AsyncClient, idp: FakeIdp, audience: str
) -> None:
    # The IdP proves who logs in, nothing else: none of its tokens is a bearer token here.
    token = idp.token(aud=audience)

    response = await client.get("/api/v1/projects", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


@pytest.mark.parametrize(
    "authorization",
    ["Bearer not-a-jwt", "Basic YWxpY2U6c2VjcmV0", "Bearer"],
)
async def test_api_with_bad_authorization(
    client: httpx.AsyncClient, idp: FakeIdp, authorization: str
) -> None:
    # Logged in as well: a bad Authorization header is not saved by the cookie.
    await log_in(client, idp)

    response = await client.get("/api/v1/projects", headers={"Authorization": authorization})

    assert response.status_code == 401


async def test_cross_origin_change_is_refused(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(client, idp)
    body = {"display_name": "sales"}

    foreign = await client.post(
        "/api/v1/projects", json=body, headers={"Origin": "http://localhost:3000"}
    )
    own = await client.post("/api/v1/projects", json=body, headers={"Origin": "http://test"})

    assert foreign.status_code == 403
    assert own.status_code == 201


async def test_cross_origin_upload_is_refused(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(client, idp)
    volume = "/api/v1/projects/@sales/catalogs/prod/volumes/shop_raw/landing"
    foreign = {"Origin": "http://evil.test"}

    for method, url in [
        ("POST", f"{volume}/uploads"),
        ("PUT", f"{volume}/uploads/0196f4a4-0000-7000-8000-000000000000/parts/1"),
        ("POST", f"{volume}/uploads/0196f4a4-0000-7000-8000-000000000000/complete"),
    ]:
        response = await client.request(method, url, content=b"x", headers=foreign)
        assert response.status_code == 403, (method, url)


async def test_cross_origin_logout_is_refused(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(client, idp)

    response = await client.post("/auth/logout", headers={"Origin": "http://evil.test"})

    assert response.status_code == 403
    assert (await client.get("/api/v1/me")).status_code == 200


# --- Who gets in ---------------------------------------------------------------------


async def register(alice: httpx.AsyncClient, **ref: str) -> dict[str, object]:
    """Alice, the platform admin, registers someone."""
    response = await alice.post("/api/v1/users", json=ref)
    assert response.status_code == 201, response.text
    return response.json()


async def test_unregistered_person_gets_no_session(client: httpx.AsyncClient, idp: FakeIdp) -> None:
    response = await log_in(client, idp, who=BOB)

    # Logged out at the IdP on the way, so signing in again can pick another account.
    assert response.headers["location"].startswith(f"{ISSUER}/protocol/openid-connect/logout?")
    assert lands_on_login_page(response) == "no-access"
    assert SESSION_COOKIE not in client.cookies


async def test_unregistered_person_at_an_idp_like_google(
    client: httpx.AsyncClient, idp: FakeIdp
) -> None:
    idp.ends_sessions = False

    response = await log_in(client, idp, who=BOB)

    assert response.headers["location"] == f"{LOGIN_PAGE}?state=no-access"


async def test_registered_email_gets_in_at_first_login(
    client: httpx.AsyncClient, idp: FakeIdp, alice: httpx.AsyncClient
) -> None:
    registered = await register(alice, email="Bob@Example.com")
    assert registered["pending"] is True

    response = await log_in(client, idp, who=BOB)

    assert response.status_code == 303
    me = (await client.get("/api/v1/me")).json()
    assert (me["user_id"], me["username"]) == (registered["id"], "bob")
    assert me["is_platform_admin"] is False
    assert (await client.get("/api/v1/projects")).json() == []


async def test_unverified_email_does_not_count(
    client: httpx.AsyncClient, idp: FakeIdp, alice: httpx.AsyncClient
) -> None:
    await register(alice, email="bob@example.com")

    response = await log_in(client, idp, who=BOB, email_verified=False)

    assert lands_on_login_page(response) == "no-access"


async def test_email_is_bound_to_the_first_identity(
    client: httpx.AsyncClient, idp: FakeIdp, alice: httpx.AsyncClient
) -> None:
    await register(alice, email="bob@example.com")
    await log_in(client, idp, who=BOB)
    client.cookies.clear()

    # Another IdP account that now claims Bob's address does not become Bob.
    response = await log_in(client, idp, who=BOB, sub="someone-else")

    assert lands_on_login_page(response) == "no-access"


async def test_platform_admins_setting_needs_a_verified_email(
    client: httpx.AsyncClient, idp: FakeIdp
) -> None:
    response = await log_in(client, idp, email_verified=False)

    assert lands_on_login_page(response) == "no-access"


async def service_account_token(alice: httpx.AsyncClient, name: str) -> tuple[str, str]:
    """A service account Alice makes in sales, and a token of it: (its id, the token)."""
    await alice.post("/api/v1/projects", json={"display_name": "sales"})
    accounts = "/api/v1/projects/@sales/service-accounts"
    account = (await alice.post(accounts, json={"name": name})).json()
    created = await alice.post(f"{accounts}/{account['id']}/tokens", json={"name": "ci"})
    return account["id"], created.json()["token"]


async def test_service_account_token_works_with_an_idp(
    client: httpx.AsyncClient, alice: httpx.AsyncClient
) -> None:
    account_id, token = await service_account_token(alice, "nightly")

    me = (await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})).json()

    assert (me["user_id"][-12:], me["username"]) == (account_id, "nightly")
    bad = {"Authorization": "Bearer tdk_revoked-or-made-up"}
    assert (await client.get("/api/v1/me", headers=bad)).status_code == 401


async def test_removed_user_is_logged_out(
    client: httpx.AsyncClient, idp: FakeIdp, alice: httpx.AsyncClient
) -> None:
    bob = await register(alice, email="bob@example.com")
    await log_in(client, idp, who=BOB)

    await alice.delete(f"/api/v1/users/{bob['id']}")

    assert (await client.get("/api/v1/me")).status_code == 401


@pytest.mark.parametrize(
    "picture",
    [
        "https://cdn.example.com/avatars/alice.png",
        "http://avatars.internal/alice.jpg",
    ],
)
async def test_picture_is_synced_and_returned(
    client: httpx.AsyncClient, idp: FakeIdp, picture: str
) -> None:
    await log_in(client, idp, picture=picture)

    me = (await client.get("/api/v1/me")).json()
    assert me["picture"] == picture
    (user,) = (await client.get("/api/v1/users")).json()
    assert user["picture"] == picture

    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/members", json={"email": "alice@example.com"})
    (member,) = (await client.get("/api/v1/projects/@sales/members")).json()
    assert member["picture"] == picture

    # Logging in again without a picture clears it to match the IdP.
    await log_in(client, idp, picture=None)
    assert (await client.get("/api/v1/me")).json()["picture"] is None


@pytest.mark.parametrize(
    "picture",
    [
        "javascript:alert(1)",
        "data:image/png;base64,AAA",
        "/relative/avatar.png",
        "",
        "   ",
        "https://cdn.example.com/a b.png",
        "https://cdn.example.com/" + "a" * 2048,
        123,
    ],
)
async def test_invalid_picture_is_ignored(
    client: httpx.AsyncClient, idp: FakeIdp, picture: object
) -> None:
    await log_in(client, idp, picture=picture)

    assert (await client.get("/api/v1/me")).json()["picture"] is None


# --- MCP server ---------------------------------------------------------------------
# Only the answers before the MCP server itself: its tools are tested in mcp_server/, and
# signing agents in in oauth/.

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Host": "127.0.0.1"}


@pytest.fixture
async def mcp_client(client: httpx.AsyncClient) -> AsyncGenerator[httpx.AsyncClient]:
    # The MCP server only accepts requests addressed to this machine (Host header).
    client.base_url = httpx.URL("http://127.0.0.1")
    yield client


async def test_mcp_needs_a_bearer_token(mcp_client: httpx.AsyncClient, idp: FakeIdp) -> None:
    await log_in(mcp_client, idp)  # a console session is not enough

    response = await mcp_client.post("/mcp", json={}, headers=MCP_HEADERS)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="http://127.0.0.1{RESOURCE_METADATA_PATH}", scope="mcp"'
    )


@pytest.mark.parametrize("token", ["nope", "tdo_made-up", "tdk_made-up"])
async def test_mcp_with_invalid_token(mcp_client: httpx.AsyncClient, token: str) -> None:
    response = await mcp_client.post(
        "/mcp", json={}, headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"}
    )

    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["www-authenticate"]


async def test_mcp_refuses_idp_tokens(mcp_client: httpx.AsyncClient, idp: FakeIdp) -> None:
    response = await mcp_client.post(
        "/mcp", json={}, headers={**MCP_HEADERS, "Authorization": f"Bearer {idp.token()}"}
    )

    assert response.status_code == 401


async def test_mcp_with_a_service_account_token(
    app: FastAPI, mcp_client: httpx.AsyncClient, alice: httpx.AsyncClient
) -> None:
    _, token = await service_account_token(alice, "bot")

    async with app.state.mcp_server.session_manager.run():
        response = await mcp_client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_projects", "arguments": {}},
            },
            # With a port: the MCP server checks the Host header against 127.0.0.1:*.
            headers={**MCP_HEADERS, "Host": "127.0.0.1:8000", "Authorization": f"Bearer {token}"},
        )

    assert response.status_code == 200, response.text
    projects = response.json()["result"]["structuredContent"]["result"]
    assert [p["display_name"] for p in projects] == ["sales"]


async def test_mcp_resource_metadata(mcp_client: httpx.AsyncClient) -> None:
    response = await mcp_client.get(RESOURCE_METADATA_PATH)

    # Ternakdata is its own authorization server, at the address the agent used.
    assert response.json() == {
        "resource": "http://127.0.0.1/mcp",
        "resource_name": "Ternakdata",
        "authorization_servers": ["http://127.0.0.1"],
        "scopes_supported": ["mcp"],
        "bearer_methods_supported": ["header"],
    }


async def test_no_auth_routes_without_idp() -> None:
    from control_plane.main import create_app

    app = create_app(Authenticator(None, timedelta(hours=1)))
    paths = {getattr(route, "path", None) for route in app.routes}

    assert "/auth/login" not in paths
    assert "/oauth/authorize" not in paths
    assert "/.well-known/oauth-authorization-server" not in paths
    assert RESOURCE_METADATA_PATH not in paths
