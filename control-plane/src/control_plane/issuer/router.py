"""The issuer's endpoints. Open, as OAuth requires: a token is the only proof.

GET  /.well-known/openid-configuration   OIDC discovery
GET  /.well-known/jwks.json              the public keys tokens are signed with
POST /oauth/token                        renews a run token (RFC 8693 token exchange)
"""

import logging
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from control_plane.db import SessionDep
from control_plane.deps import IssuerDep, RunEnvironmentDep
from control_plane.issuer.service import InvalidTokenError
from control_plane.issuer.subjects import CATALOG_SERVER_AUDIENCE
from control_plane.runs.tokens import RenewalRefused, renew_run_token

logger = logging.getLogger(__name__)

TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"
SUBJECT_TOKEN_TYPES = {ACCESS_TOKEN, "urn:ietf:params:oauth:token-type:jwt"}
# Parameters that may be given more than once (RFC 8693, section 2.1).
MULTIPLE = {"audience", "resource"}
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}

router = APIRouter(include_in_schema=False)


@router.get("/.well-known/openid-configuration")
async def discovery(issuer: IssuerDep) -> dict[str, Any]:
    return issuer.discovery()


@router.get("/.well-known/jwks.json")
async def jwks(issuer: IssuerDep) -> JSONResponse:
    return JSONResponse(issuer.keys.jwks(), headers={"Cache-Control": "public, max-age=300"})


@router.post("/oauth/token")
async def token(
    request: Request, session: SessionDep, issuer: IssuerDep, environment: RunEnvironmentDep
) -> JSONResponse:
    """Renews a run token that is still valid while its run is running. Takes the form
    Iceberg clients send; any `Authorization` header is ignored."""
    media_type = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if media_type != "application/x-www-form-urlencoded":
        return _error("invalid_request", "Send the form as application/x-www-form-urlencoded")
    params = parse_qs((await request.body()).decode(errors="replace"), keep_blank_values=True)
    repeated = sorted(name for name, values in params.items() if len(values) > 1)
    if set(repeated) - MULTIPLE:
        return _error("invalid_request", f"Given more than once: {', '.join(repeated)}")
    form = {name: values[0] for name, values in params.items()}

    if form.get("grant_type") != TOKEN_EXCHANGE:
        return _error("unsupported_grant_type", f"Only {TOKEN_EXCHANGE} is supported")
    if not form.get("subject_token"):
        return _error("invalid_request", "subject_token is missing")
    if form.get("subject_token_type") not in SUBJECT_TOKEN_TYPES:
        return _error("invalid_request", f"subject_token_type must be {ACCESS_TOKEN}")
    if form.get("requested_token_type", ACCESS_TOKEN) != ACCESS_TOKEN:
        return _error("invalid_request", f"Only {ACCESS_TOKEN} can be issued")
    if any(audience != CATALOG_SERVER_AUDIENCE for audience in params.get("audience", [])):
        return _error("invalid_target", f"Tokens are issued for {CATALOG_SERVER_AUDIENCE} only")

    try:
        claims = issuer.verify(form["subject_token"], CATALOG_SERVER_AUDIENCE)
    except InvalidTokenError as exc:
        logger.info("token exchange refused: %s", exc)
        return _error("invalid_grant", "The subject token is not valid or has expired")
    try:
        renewed = await renew_run_token(session, claims, issuer, environment.run_token_lifetime)
    except RenewalRefused as exc:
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
