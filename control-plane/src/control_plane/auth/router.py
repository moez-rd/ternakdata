"""Console login through the IdP: Authorization Code flow with PKCE, finished server side.

The browser never sees an IdP token. After login it holds only our session cookie
(HttpOnly), so scripts on the page cannot read anything worth stealing.

    GET  /auth/login?next=/console/...   start: redirect to the IdP's login page
    GET  /auth/callback                  the IdP sends the browser back here
    POST /auth/logout                    end our session, then the IdP's

Every way out that is not a session ends on the console's sign-in page (LOGIN_PAGE),
with an Outcome as `state` in the query. `state` because that is the parameter an IdP
hands back after logging out (RP-initiated logout), so the page reads one parameter
whichever way the browser came, and the IdP needs one post-logout URI registered.
"""

import base64
import hashlib
import json
import logging
import secrets
import uuid
from dataclasses import asdict, dataclass
from enum import StrEnum
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel

from control_plane.auth.authenticator import Authenticator, same_origin
from control_plane.auth.deps import AuthenticatorDep, PrincipalDep
from control_plane.auth.oidc import IdpError, InvalidTokenError, OidcClient
from control_plane.auth.principal import identity_from_claims
from control_plane.auth.sessions import SESSION_COOKIE, create_session, end_session
from control_plane.db import SessionDep
from control_plane.deps import RuntimeDep
from control_plane.users.admission import admit

logger = logging.getLogger(__name__)

LOGIN_COOKIE = "ternakdata_login"
LOGIN_COOKIE_PATH = "/auth/callback"
# Time to finish logging in at the IdP, in seconds.
LOGIN_TIMEOUT = 600
DEFAULT_NEXT = "/console/"
# The console's sign-in page (console/src/routes/login.tsx).
LOGIN_PAGE = "/console/login"


class Outcome(StrEnum):
    """Why the browser is on the sign-in page. The page words each one for people."""

    SIGNED_OUT = "signed-out"
    NO_ACCESS = "no-access"  # the IdP knows them, Ternakdata does not
    CANCELLED = "cancelled"  # they said no at the IdP
    EXPIRED = "expired"  # too slow, or finished in another browser than it started in
    FAILED = "failed"  # anything else; the log says what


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
    picture: str | None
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
        picture=principal.picture,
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
    runtime: RuntimeDep,
    authenticator: AuthenticatorDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
) -> Response:
    oidc = _oidc(authenticator)
    attempt = LoginAttempt.decode(request.cookies.get(LOGIN_COOKIE))
    if error is not None:
        logger.info("the IdP refused a login: %s", error_description or error)
        cancelled = error == "access_denied"
        return _to_login_page(request, Outcome.CANCELLED if cancelled else Outcome.FAILED)
    if attempt is None:
        logger.info("login refused: no login cookie (too slow, or another browser)")
        return _to_login_page(request, Outcome.EXPIRED)
    if state is None or not secrets.compare_digest(state, attempt.state):
        logger.warning("login refused: state does not match this browser's login")
        return _to_login_page(request, Outcome.EXPIRED)
    if code is None:
        logger.warning("login failed: the IdP sent no authorization code")
        return _to_login_page(request, Outcome.FAILED)

    try:
        id_token = await oidc.exchange_code(
            code=code, redirect_uri=_callback_url(request), code_verifier=attempt.verifier
        )
        claims = await oidc.verify_id_token(id_token, nonce=attempt.nonce)
    except IdpError as exc:
        logger.warning("login failed: %s", exc)
        return _to_login_page(request, Outcome.FAILED)
    except InvalidTokenError as exc:
        logger.warning("login failed, ID token rejected: %s", exc)
        return _to_login_page(request, Outcome.FAILED)

    identity = identity_from_claims(claims, oidc.config.groups_claim)
    user = await admit(db, identity, authenticator.platform_admins, runtime.applier(db))
    if user is None:
        logger.info("%s is not registered, login refused", identity.username)
        # They stay logged in at the IdP, so a new login would come straight back here:
        # log them out there first, so they can log in with another account.
        url = await _log_out_at_idp(request, oidc, id_token, Outcome.NO_ACCESS)
        response = RedirectResponse(url, status.HTTP_303_SEE_OTHER)
        response.delete_cookie(LOGIN_COOKIE, path=LOGIN_COOKIE_PATH)
        return response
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
    if not same_origin(request.headers.get("origin"), str(request.base_url)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-origin request refused")
    cookie = request.cookies.get(SESSION_COOKIE)
    session = await end_session(db, cookie) if cookie else None

    if session is None:
        url = _login_page_url(request, Outcome.SIGNED_OUT)
    else:
        url = await _log_out_at_idp(request, oidc, session.id_token, Outcome.SIGNED_OUT)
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


def _login_page(request: Request) -> str:
    """The sign-in page's absolute URL: the post-logout URI registered at the IdP."""
    return str(request.base_url) + LOGIN_PAGE.removeprefix("/")


def _login_page_url(request: Request, outcome: Outcome) -> str:
    return f"{_login_page(request)}?{urlencode({'state': outcome})}"


def _to_login_page(request: Request, outcome: Outcome) -> RedirectResponse:
    """A login that made no session: to the sign-in page, which says why."""
    response = RedirectResponse(_login_page_url(request, outcome), status.HTTP_303_SEE_OTHER)
    response.delete_cookie(LOGIN_COOKIE, path=LOGIN_COOKIE_PATH)
    return response


async def _log_out_at_idp(
    request: Request, oidc: OidcClient, id_token: str, outcome: Outcome
) -> str:
    """Where to send the browser to log out at the IdP, then land on the sign-in page."""
    try:
        return await oidc.end_session_url(
            id_token_hint=id_token, post_logout_redirect_uri=_login_page(request), state=outcome
        )
    except IdpError as exc:
        # Our side is done either way; the IdP's session ends when it expires.
        logger.warning("could not log out at the IdP: %s", exc)
        return _login_page_url(request, outcome)
