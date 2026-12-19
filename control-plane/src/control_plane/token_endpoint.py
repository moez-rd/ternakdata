"""The shared OAuth token endpoint (POST /oauth/token).

Dispatches RFC 8693 token exchange for run tokens (always enabled) and, when an IdP is
configured, authorization-code and refresh-token grants for the MCP authorization server.
No client authenticates: any `Authorization` header is ignored.
"""

import logging
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import SessionDep
from control_plane.deps import IssuerDep, RunEnvironmentDep
from control_plane.issuer.service import TOKEN_EXCHANGE, Issuer
from control_plane.issuer.subjects import CATALOG_SERVER_AUDIENCE
from control_plane.oauth.protocol import AUTHORIZATION_CODE, REFRESH_TOKEN, exchange_grant
from control_plane.oauth.tokens import GrantError
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.tokens import RunTokenRefused, renew_run_token

logger = logging.getLogger(__name__)

ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
SUBJECT_TOKEN_TYPES = {ACCESS_TOKEN, "urn:ietf:params:oauth:token-type:jwt"}
# Parameters that may be given more than once (RFC 8693, section 2.1).
MULTIPLE = {"audience", "resource"}
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def create_token_router(*, include_mcp_grants: bool) -> APIRouter:
    """Builds the `/oauth/token` router, enabling MCP grants only when the IdP is on."""
    router = APIRouter(include_in_schema=False)

    @router.post("/oauth/token")
    async def token(
        request: Request, session: SessionDep, issuer: IssuerDep, environment: RunEnvironmentDep
    ) -> JSONResponse:
        media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if media_type != "application/x-www-form-urlencoded":
            return _error("invalid_request", "Send the form as application/x-www-form-urlencoded")
        params = parse_qs((await request.body()).decode(errors="replace"), keep_blank_values=True)
        repeated = sorted(name for name, values in params.items() if len(values) > 1)
        if set(repeated) - MULTIPLE:
            return _error("invalid_request", f"Given more than once: {', '.join(repeated)}")
        form = {name: values[0] for name, values in params.items()}

        grant_type = form.get("grant_type")
        if include_mcp_grants and grant_type in (AUTHORIZATION_CODE, REFRESH_TOKEN):
            try:
                payload = await exchange_grant(
                    session, grant_type, form, len(params.get("resource", []))
                )
            except GrantError as exc:
                logger.info("%s grant refused: %s", grant_type, exc.description)
                return _error(exc.error, exc.description)
            return JSONResponse(payload, headers=NO_STORE)
        if grant_type != TOKEN_EXCHANGE:
            return _error("unsupported_grant_type", f"Unsupported grant_type: {grant_type}")
        return await _exchange(session, issuer, environment, form, params)

    return router


async def _exchange(
    session: AsyncSession,
    issuer: Issuer,
    environment: RunEnvironment,
    form: dict[str, str],
    params: dict[str, list[str]],
) -> JSONResponse:
    if not form.get("subject_token"):
        return _error("invalid_request", "subject_token is missing")
    if form.get("subject_token_type") not in SUBJECT_TOKEN_TYPES:
        return _error("invalid_request", f"subject_token_type must be {ACCESS_TOKEN}")
    if form.get("requested_token_type", ACCESS_TOKEN) != ACCESS_TOKEN:
        return _error("invalid_request", f"Only {ACCESS_TOKEN} can be issued")
    if any(audience != CATALOG_SERVER_AUDIENCE for audience in params.get("audience", [])):
        return _error("invalid_target", f"Tokens are issued for {CATALOG_SERVER_AUDIENCE} only")

    try:
        renewed = await renew_run_token(
            session, issuer, form["subject_token"], environment.run_token_lifetime
        )
    except RunTokenRefused as exc:
        logger.info("token exchange refused: %s", exc)
        return _error("invalid_grant", str(exc))
    return JSONResponse(
        {
            "access_token": renewed.value,
            "issued_token_type": ACCESS_TOKEN,
            "token_type": "Bearer",
            "expires_in": renewed.expires_in(),
        },
        headers=NO_STORE,
    )


def _error(error: str, description: str) -> JSONResponse:
    """An OAuth error response (RFC 6749, section 5.2)."""
    return JSONResponse(
        {"error": error, "error_description": description},
        status.HTTP_400_BAD_REQUEST,
        headers=NO_STORE,
    )
