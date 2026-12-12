"""The MCP server's authorization server: OAuth 2.1, authorization code flow with PKCE.

An agent signs in as the person using it. The person logs in at the IdP through the
console login (the IdP's tokens stay here) and says yes once per agent on the consent
page. The agent gets opaque tokens valid only at /mcp.

    GET  /.well-known/oauth-authorization-server   metadata (RFC 8414)
    GET  /oauth/authorize                          sign in, consent, back with a code
    POST /oauth/token                              codes and refresh tokens for tokens
                                                   (issuer/router.py: one token endpoint)

Only registered when an IdP is configured: without one nobody can sign in.
"""

import re
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse

from control_plane.auth.authenticator import SESSION_COOKIE
from control_plane.auth.sessions import find_session
from control_plane.db import SessionDep
from control_plane.deps import ClientResolverDep
from control_plane.issuer.router import TOKEN_EXCHANGE
from control_plane.oauth.clients import ClientError
from control_plane.oauth.models import Authorization
from control_plane.oauth.resource import base_url, mcp_url
from control_plane.oauth.service import redirect_back, remembered_app, with_query
from control_plane.oauth.tokens import CONSENT_TIMEOUT, SCOPE, issue_code

# The console's page for the consent and for requests that cannot go back to the app
# (console/src/routes/authorize.tsx).
CONSENT_PAGE = "/console/authorize"
LOGIN = "/auth/login"
# RFC 7636: 43 to 128 characters of the unreserved set.
CODE_CHALLENGE = re.compile(r"[A-Za-z0-9\-._~]{43,128}")

router = APIRouter(include_in_schema=False)


@router.get("/.well-known/oauth-authorization-server")
async def metadata(request: Request) -> dict[str, Any]:
    issuer = base_url(request)
    return {
        "issuer": issuer,
        "authorization_endpoint": f"{issuer}/oauth/authorize",
        "token_endpoint": f"{issuer}/oauth/token",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token", TOKEN_EXCHANGE],
        # Public clients only: PKCE is their proof.
        "token_endpoint_auth_methods_supported": ["none"],
        "code_challenge_methods_supported": ["S256"],
        "scopes_supported": [SCOPE],
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


@router.get("/oauth/authorize")
async def authorize(
    request: Request, db: SessionDep, clients: ClientResolverDep
) -> RedirectResponse:
    params = parse_qs(request.url.query, keep_blank_values=True)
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

    issuer = base_url(request)
    resource = mcp_url(request)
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
        expires_at=datetime.now(UTC) + CONSENT_TIMEOUT,
    )

    def back(error: str, description: str) -> RedirectResponse:
        url = redirect_back(pending, {"error": error, "error_description": description})
        return RedirectResponse(url, status.HTTP_303_SEE_OTHER)

    if form.get("response_type") != "code":
        return back("unsupported_response_type", "Only response_type=code is supported")
    if form.get("code_challenge_method") != "S256" or not CODE_CHALLENGE.fullmatch(
        pending.code_challenge
    ):
        return back("invalid_request", "PKCE is required: a code_challenge with method S256")
    if set(form.get("scope", SCOPE).split()) - {SCOPE}:
        return back("invalid_scope", f"The only scope is {SCOPE}")
    if form.get("resource", resource) != resource:
        return back("invalid_target", f"Tokens are issued for {resource} only")

    cookie = request.cookies.get(SESSION_COOKIE)
    found = await find_session(db, cookie) if cookie else None
    if found is None:
        # Log in first, through the console login; it comes back here.
        next_url = request.url.path + "?" + request.url.query
        login = f"{LOGIN}?{urlencode({'next': next_url})}"
        return RedirectResponse(login, status.HTTP_303_SEE_OTHER)
    _, user = found
    pending.user_id = user.id
    db.add(pending)

    app = await remembered_app(db, user.id, client.client_id)
    forced = "consent" in form.get("prompt", "").split()
    if app is not None and not forced:
        # Said yes to this app before: no page.
        app.client_name = client.name
        code = await issue_code(db, pending)
        return RedirectResponse(redirect_back(pending, {"code": code}), status.HTTP_303_SEE_OTHER)
    await db.commit()
    page = with_query(CONSENT_PAGE, {"request": str(pending.id)})
    return RedirectResponse(page, status.HTTP_303_SEE_OTHER)


def _stuck(message: str) -> RedirectResponse:
    """A request the app cannot be told about: the console page says what went wrong."""
    return RedirectResponse(with_query(CONSENT_PAGE, {"error": message}), status.HTTP_303_SEE_OTHER)
