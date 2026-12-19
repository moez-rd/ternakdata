"""OAuth 2.1 authorization-server protocol for the MCP server, and where /mcp lives.

Built from the request, as the console login's callback is: the URL an agent was given is
the one its tokens are bound to. Behind a reverse proxy, the proxy must pass the original
host and scheme on (uvicorn's --proxy-headers).
"""

import re
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.requests import Request

from control_plane.auth.sessions import find_session
from control_plane.issuer.service import TOKEN_EXCHANGE
from control_plane.oauth import tokens
from control_plane.oauth.clients import ClientError, ClientResolver
from control_plane.oauth.models import Authorization, ConnectedApp

MCP_PATH = "/mcp"
# RFC 9728: tells MCP clients which authorization server issues tokens for /mcp.
RESOURCE_METADATA_PATH = "/.well-known/oauth-protected-resource" + MCP_PATH

AUTHORIZATION_CODE = "authorization_code"
REFRESH_TOKEN = "refresh_token"

# The console's page for consent and for requests that cannot go back to the app
# (console/src/routes/authorize.tsx).
CONSENT_PAGE = "/console/authorize"
LOGIN = "/auth/login"
# RFC 7636: 43 to 128 characters of the unreserved set.
CODE_CHALLENGE = re.compile(r"[A-Za-z0-9\-._~]{43,128}")


def base_url(request: Request) -> str:
    """The control plane's URL: also the authorization server's identifier (`issuer`)."""
    return str(request.base_url).rstrip("/")


def mcp_url(request: Request) -> str:
    """The MCP server's URL: the resource its tokens are for (their audience)."""
    return base_url(request) + MCP_PATH


def with_query(url: str, params: Mapping[str, str]) -> str:
    """`url` with `params` added to its own query."""
    parts = urlsplit(url)
    query = urlencode([*parse_qsl(parts.query, keep_blank_values=True), *params.items()])
    return urlunsplit(parts._replace(query=query))


def redirect_back(authorization: Authorization, params: Mapping[str, str]) -> str:
    """The client's redirect URI with `params`, its state and our issuer (RFC 9207)."""
    extra = dict(params)
    if authorization.state is not None:
        extra["state"] = authorization.state
    extra["iss"] = authorization.issuer
    return with_query(authorization.redirect_uri, extra)


async def remembered_app(
    db: AsyncSession, user_id: uuid.UUID, client_id: str
) -> ConnectedApp | None:
    return await db.scalar(
        select(ConnectedApp).where(
            ConnectedApp.user_id == user_id, ConnectedApp.client_id == client_id
        )
    )


def server_metadata(issuer: str) -> dict[str, Any]:
    """OAuth 2.0 Authorization Server Metadata (RFC 8414) for the MCP server."""
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": [AUTHORIZATION_CODE, REFRESH_TOKEN, TOKEN_EXCHANGE],
        # Public clients only: PKCE is their proof.
        "token_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": [tokens.SCOPE],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


async def authorize(
    db: AsyncSession,
    clients: ClientResolver,
    query: str,
    *,
    issuer: str,
    resource: str,
    login_next: str,
    session_cookie: str | None,
) -> str:
    """Handles an OAuth 2.1 authorization request and returns the URL to redirect to."""
    params = parse_qs(query, keep_blank_values=True)
    repeated = sorted(name for name, values in params.items() if len(values) > 1)
    form = {name: values[0] for name, values in params.items()}

    # Until the client and its redirect URI are known good, errors stay here: sending the
    # browser to an unchecked URI would make us an open redirector.
    if repeated:
        return _stuck(f"Given more than once: {', '.join(repeated)}")
    client_id = form.get("client_id")
    if not client_id:
        return _stuck("The app sent no client_id")
    try:
        client = await clients.resolve(db, client_id)
    except ClientError as exc:
        return _stuck(str(exc))
    redirect_uri = form.get("redirect_uri")
    if not redirect_uri or not client.allows(redirect_uri):
        return _stuck(f"{client.name} asked to go back to an address it has not registered")

    pending = Authorization(
        # Set now: the consent page's URL carries it.
        id=uuid.uuid7(),
        client_id=client.client_id,
        client_name=client.name,
        redirect_uri=redirect_uri,
        state=form.get("state"),
        code_challenge=form.get("code_challenge", ""),
        resource=resource,
        issuer=issuer,
        expires_at=datetime.now(UTC) + tokens.CONSENT_TIMEOUT,
    )

    def back(error: str, description: str) -> str:
        return redirect_back(pending, {"error": error, "error_description": description})

    if form.get("response_type") != "code":
        return back("unsupported_response_type", "Only response_type=code is supported")
    if form.get("code_challenge_method") != "S256" or not CODE_CHALLENGE.fullmatch(
        pending.code_challenge
    ):
        return back("invalid_request", "PKCE is required: a code_challenge with method S256")
    if set(form.get("scope", tokens.SCOPE).split()) - {tokens.SCOPE}:
        return back("invalid_scope", f"The only scope is {tokens.SCOPE}")
    if form.get("resource", resource) != resource:
        return back("invalid_target", f"Tokens are issued for {resource} only")

    found = await find_session(db, session_cookie) if session_cookie else None
    if found is None:
        # Log in first, through the console login; it comes back here.
        return f"{LOGIN}?{urlencode({'next': login_next})}"
    _, user = found
    pending.user_id = user.id
    db.add(pending)

    app = await remembered_app(db, user.id, client.client_id)
    forced = "consent" in form.get("prompt", "").split()
    if app is not None and not forced:
        # Said yes to this app before: no page.
        app.client_name = client.name
        code = await tokens.issue_code(db, pending)
        return redirect_back(pending, {"code": code})
    await db.commit()
    return with_query(CONSENT_PAGE, {"request": str(pending.id)})


async def exchange_grant(
    session: AsyncSession, grant_type: str, form: Mapping[str, str], resources: int
) -> dict[str, Any]:
    """Trades an authorization code (with PKCE verifier) or refresh token for MCP tokens."""
    required = ["client_id"] + (
        ["code", "redirect_uri", "code_verifier"]
        if grant_type == AUTHORIZATION_CODE
        else [REFRESH_TOKEN]
    )
    missing = [name for name in required if not form.get(name)]
    if missing:
        raise tokens.GrantError("invalid_request", f"Missing: {', '.join(missing)}")
    if resources > 1:
        raise tokens.GrantError(
            "invalid_target", "Tokens are issued for one resource, the MCP server"
        )
    if set(form.get("scope", tokens.SCOPE).split()) - {tokens.SCOPE}:
        raise tokens.GrantError("invalid_scope", f"The only scope is {tokens.SCOPE}")
    if grant_type == AUTHORIZATION_CODE:
        pair = await tokens.exchange_code(
            session,
            client_id=form["client_id"],
            code=form["code"],
            redirect_uri=form["redirect_uri"],
            verifier=form["code_verifier"],
            resource=form.get("resource"),
        )
    else:
        pair = await tokens.refresh(
            session,
            client_id=form["client_id"],
            token=form[REFRESH_TOKEN],
            resource=form.get("resource"),
        )
    return {
        "access_token": pair.access_token,
        "token_type": "Bearer",
        "expires_in": pair.expires_in,
        "refresh_token": pair.refresh_token,
        "scope": tokens.SCOPE,
    }


def _stuck(message: str) -> str:
    """A request the app cannot be told about: the console page says what went wrong."""
    return with_query(CONSENT_PAGE, {"error": message})
