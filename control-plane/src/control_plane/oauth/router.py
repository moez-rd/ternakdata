"""The MCP server's authorization server: OAuth 2.1, authorization code flow with PKCE.

An agent signs in as the person using it. The person logs in at the IdP through the
console login (the IdP's tokens stay here) and says yes once per agent on the consent
page. The agent gets opaque tokens valid only at /mcp.

    GET  /.well-known/oauth-authorization-server   metadata (RFC 8414)
    GET  /oauth/authorize                          sign in, consent, back with a code
    POST /oauth/token                              codes and refresh tokens for tokens
                                                   (token_endpoint.py)

Only registered when an IdP is configured: without one nobody can sign in.
"""

from typing import Any

from fastapi import APIRouter, Request, status
from fastapi.responses import RedirectResponse

from control_plane.auth.authenticator import SESSION_COOKIE
from control_plane.db import SessionDep
from control_plane.deps import ClientResolverDep
from control_plane.oauth import protocol

router = APIRouter(include_in_schema=False)


@router.get("/.well-known/oauth-authorization-server")
async def metadata(request: Request) -> dict[str, Any]:
    return protocol.server_metadata(protocol.base_url(request))


@router.get("/oauth/authorize")
async def authorize(
    request: Request, db: SessionDep, clients: ClientResolverDep
) -> RedirectResponse:
    url = await protocol.authorize(
        db,
        clients,
        request.url.query,
        issuer=protocol.base_url(request),
        resource=protocol.mcp_url(request),
        login_next=f"{request.url.path}?{request.url.query}",
        session_cookie=request.cookies.get(SESSION_COOKIE),
    )
    return RedirectResponse(url, status.HTTP_303_SEE_OTHER)
