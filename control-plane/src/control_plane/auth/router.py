"""Console login through the IdP: Authorization Code flow with PKCE, finished server side.

The browser never sees an IdP token. After login it holds only our session cookie
(HttpOnly), so scripts on the page cannot read anything worth stealing.

    GET  /auth/login?next=/console/...   start: redirect to the IdP's login page
    GET  /auth/callback                  the IdP sends the browser back here
    POST /auth/logout                    end our session, then the IdP's
"""

import base64
import hashlib
import html
import json
import logging
import secrets
import uuid
from dataclasses import asdict, dataclass

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from pydantic import BaseModel

from control_plane.auth.authenticator import SESSION_COOKIE, Authenticator, same_origin
from control_plane.auth.deps import AuthenticatorDep, PrincipalDep
from control_plane.auth.oidc import IdpError, InvalidTokenError, OidcClient
from control_plane.auth.principal import identity_from_claims
from control_plane.auth.sessions import create_session, end_session
from control_plane.db import SessionDep
from control_plane.users.admission import admit

logger = logging.getLogger(__name__)

LOGIN_COOKIE = "ternakdata_login"
LOGIN_COOKIE_PATH = "/auth/callback"
# Time to finish logging in at the IdP, in seconds.
LOGIN_TIMEOUT = 600
DEFAULT_NEXT = "/console/"

# Only registered when an IdP is configured (see main.create_app).
router = APIRouter(prefix="/auth", include_in_schema=False)
# Always registered: the console asks it who is logged in.
me_router = APIRouter(tags=["auth"])


class MeRead(BaseModel):
    # None while authentication is off.
    user_id: uuid.UUID | None
    username: str
    display_name: str
    email: str | None
    groups: list[str]
    is_platform_admin: bool
    auth_enabled: bool


@me_router.get("/me")
async def me(principal: PrincipalDep, authenticator: AuthenticatorDep) -> MeRead:
    return MeRead(
        user_id=principal.user_id,
        username=principal.username,
        display_name=principal.display_name,
        email=principal.email,
        groups=list(principal.groups),
        is_platform_admin=principal.is_platform_admin,
        auth_enabled=authenticator.enabled,
    )


@dataclass(frozen=True)
class LoginAttempt:
    """What the callback must check, kept in a short-lived cookie in this browser."""

    state: str  # must come back from the IdP unchanged: the login started here
    nonce: str  # must be in the ID token: the token was made for this login
    verifier: str  # PKCE: proves to the IdP that we started this login
    next: str  # where to go after logging in

    def encode(self) -> str:
        # Unpadded: "=" would make the cookie value one that needs quoting.
        return base64.urlsafe_b64encode(json.dumps(asdict(self)).encode()).rstrip(b"=").decode()

    @classmethod
    def decode(cls, value: str | None) -> LoginAttempt | None:
        if not value:
            return None
        try:
            return cls(**json.loads(base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))))
        except ValueError, TypeError:
            return None


@router.get("/login")
async def login(
    request: Request, authenticator: AuthenticatorDep, next: str = DEFAULT_NEXT
) -> RedirectResponse:
    oidc = _oidc(authenticator)
    attempt = LoginAttempt(
        state=secrets.token_urlsafe(32),
        nonce=secrets.token_urlsafe(32),
        verifier=secrets.token_urlsafe(64),
        next=_local_path(next),
    )
    url = await oidc.authorization_url(
        redirect_uri=_callback_url(request),
        state=attempt.state,
        nonce=attempt.nonce,
        code_challenge=_code_challenge(attempt.verifier),
    )
    response = RedirectResponse(url, status.HTTP_302_FOUND)
    response.set_cookie(
        LOGIN_COOKIE,
        attempt.encode(),
        max_age=LOGIN_TIMEOUT,
        path=LOGIN_COOKIE_PATH,
        httponly=True,
        # Lax: sent along when the IdP redirects the browser back (a top-level GET).
        samesite="lax",
        secure=_is_https(request),
    )
    return response


@router.get("/callback", name="auth_callback")
async def callback(
    request: Request,
    db: SessionDep,
    authenticator: AuthenticatorDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> Response:
    oidc = _oidc(authenticator)
    attempt = LoginAttempt.decode(request.cookies.get(LOGIN_COOKIE))
    if error is not None:
        return _login_failed(
            f"The identity provider refused the login: {error_description or error}"
        )
    if attempt is None:
        return _login_failed("The login took too long, or was started in another browser.")
    if state is None or not secrets.compare_digest(state, attempt.state):
        return _login_failed("This login was not started from this browser.")
    if code is None:
        return _login_failed("The identity provider sent no authorization code.")

    try:
        id_token = await oidc.exchange_code(
            code=code, redirect_uri=_callback_url(request), code_verifier=attempt.verifier
        )
        claims = await oidc.verify_id_token(id_token, nonce=attempt.nonce)
    except IdpError as exc:
        logger.warning("login failed: %s", exc)
        return _login_failed(str(exc))
    except InvalidTokenError as exc:
        logger.warning("login failed, ID token rejected: %s", exc)
        return _login_failed("The identity provider's ID token was not valid.")

    identity = identity_from_claims(claims, oidc.config.groups_claim)
    user = await admit(db, identity, authenticator.platform_admins)
    if user is None:
        logger.info("%s is not registered, login refused", identity.username)
        return await _no_access(request, oidc, identity.email or identity.username, id_token)
    lifetime = authenticator.session_lifetime
    token = await create_session(db, user, identity.groups, id_token, lifetime)
    logger.info("%s logged in", identity.username)

    response = RedirectResponse(attempt.next, status.HTTP_303_SEE_OTHER)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(lifetime.total_seconds()),
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_https(request),
    )
    response.delete_cookie(LOGIN_COOKIE, path=LOGIN_COOKIE_PATH)
    return response


@router.post("/logout")
async def logout(
    request: Request, db: SessionDep, authenticator: AuthenticatorDep
) -> RedirectResponse:
    oidc = _oidc(authenticator)
    if not same_origin(request):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-origin request refused")
    cookie = request.cookies.get(SESSION_COOKIE)
    session = await end_session(db, cookie) if cookie else None

    after = str(request.base_url) + DEFAULT_NEXT.removeprefix("/")
    url = after
    if session is not None:
        try:
            url = await oidc.end_session_url(
                id_token_hint=session.id_token, post_logout_redirect_uri=after
            )
        except IdpError as exc:
            # Our session is gone either way; the IdP's ends when it expires.
            logger.warning("could not log out at the IdP: %s", exc)
    response = RedirectResponse(url, status.HTTP_303_SEE_OTHER)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


def _oidc(authenticator: Authenticator) -> OidcClient:
    # The router is only registered with an IdP configured; this keeps type checkers sure.
    assert authenticator.oidc is not None
    return authenticator.oidc


def _callback_url(request: Request) -> str:
    # Built from the Host header, so it works on every address we are reached at: the
    # Vite dev server's proxy, or our own port. The IdP only accepts registered ones.
    return str(request.url_for("auth_callback"))


def _code_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def _local_path(value: str) -> str:
    """`next` only within this site: a login link must not send people elsewhere."""
    if value.startswith("/") and not value.startswith("//") and "\\" not in value:
        return value
    return DEFAULT_NEXT


def _is_https(request: Request) -> bool:
    return request.url.scheme == "https"


def _login_failed(message: str) -> HTMLResponse:
    body = (
        "<!doctype html><title>Login failed</title>"
        f"<h1>Login failed</h1><p>{html.escape(message)}</p>"
        '<p><a href="/auth/login">Try again</a></p>'
    )
    response = HTMLResponse(body, status.HTTP_400_BAD_REQUEST)
    response.delete_cookie(LOGIN_COOKIE, path=LOGIN_COOKIE_PATH)
    return response


async def _no_access(request: Request, oidc: OidcClient, who: str, id_token: str) -> HTMLResponse:
    """The IdP knows this person, but Ternak Data does not: no session is made.

    They stay logged in at the IdP, so a new login would come straight back here. The
    link logs them out there first, so they can log in with another account.
    """
    after = str(request.base_url) + DEFAULT_NEXT.removeprefix("/")
    try:
        switch = await oidc.end_session_url(id_token_hint=id_token, post_logout_redirect_uri=after)
    except IdpError:
        switch = after
    body = (
        "<!doctype html><title>No access</title>"
        f"<h1>No access</h1><p>{html.escape(who)} is not registered in Ternak Data. "
        "Ask a platform administrator to add you.</p>"
        f'<p><a href="{html.escape(switch)}">Log in with another account</a></p>'
    )
    response = HTMLResponse(body, status.HTTP_403_FORBIDDEN)
    response.delete_cookie(LOGIN_COOKIE, path=LOGIN_COOKIE_PATH)
    return response
