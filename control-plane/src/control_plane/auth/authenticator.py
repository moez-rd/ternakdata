"""Finds out who is calling, for the API, the MCP server and the console."""

import logging
from datetime import timedelta

from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import InvalidTokenError, OidcClient
from control_plane.auth.principal import (
    LOCAL_PRINCIPAL,
    Identity,
    Principal,
    identity_from_claims,
)
from control_plane.auth.sessions import find_session
from control_plane.service_accounts.tokens import is_token, token_user
from control_plane.users.admission import admit, principal_of

logger = logging.getLogger(__name__)

SESSION_COOKIE = "ternakdata_session"
# Methods that change something: a cookie alone is not enough for them (see `authenticate`).
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NOT_REGISTERED = "This identity is not registered in Ternakdata"


class Authenticator:
    """Who is calling: a bearer token or a session cookie (console).

    A bearer token is the IdP's (people's scripts, service accounts with client
    credentials) or one Ternakdata issued a service account.

    Without an OIDC client authentication is off: every caller is LOCAL_PRINCIPAL, except
    one that sends a token Ternakdata issued. That token is still checked, so service
    accounts can be tried out without an IdP.
    """

    def __init__(
        self,
        oidc: OidcClient | None,
        session_lifetime: timedelta,
        platform_admins: frozenset[str] = frozenset(),
    ) -> None:
        self.oidc = oidc
        self.session_lifetime = session_lifetime
        # Emails that become platform admins at login (PLATFORM_ADMINS).
        self.platform_admins = platform_admins

    @property
    def enabled(self) -> bool:
        return self.oidc is not None

    async def aclose(self) -> None:
        if self.oidc is not None:
            await self.oidc.aclose()

    async def authenticate(self, request: Request, db: AsyncSession) -> Principal:
        """The caller, or HTTPException 401 (not logged in) or 403 (not let in)."""
        # A bearer token wins over a cookie: a rejected token is not retried as a cookie.
        authorization = request.headers.get("authorization")
        if authorization is not None and (self.enabled or self.carries_own_token(authorization)):
            return await self.from_bearer(db, authorization)
        if self.oidc is None:
            return LOCAL_PRINCIPAL

        cookie = request.cookies.get(SESSION_COOKIE)
        found = await find_session(db, cookie) if cookie else None
        if found is None:
            raise _unauthorized("Not logged in")
        # The browser sends the cookie with any request to us, also one that another site
        # makes it send. SameSite=Lax stops other sites; this also stops other origins on
        # the same site (another port on localhost, a sibling subdomain).
        if request.method in UNSAFE_METHODS and not same_origin(request):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-origin request refused")
        session, user = found
        return principal_of(user, tuple(session.groups))

    async def from_bearer(self, db: AsyncSession, authorization: str) -> Principal:
        """The caller from an `Authorization: Bearer` header.

        HTTPException 401 if the token is not valid, 403 if it is but its identity is
        not a registered user.
        """
        token = _bearer_token(authorization)
        if token is not None and is_token(token):
            user = await token_user(db, token)
            if user is None:
                raise _unauthorized("Invalid, expired or revoked token")
            return principal_of(user, ())
        if self.oidc is None:
            return LOCAL_PRINCIPAL
        identity = await self.bearer_identity(authorization)
        if identity is None:
            raise _unauthorized("Invalid or expired bearer token")
        user = await admit(db, identity, self.platform_admins)
        if user is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_REGISTERED)
        return principal_of(user, identity.groups)

    async def bearer_identity(self, authorization: str) -> Identity | None:
        """Who the IdP says a bearer token's holder is, or None if the token is not valid."""
        token = _bearer_token(authorization)
        if self.oidc is None or token is None:
            return None
        try:
            claims = await self.oidc.verify_access_token(token)
        except InvalidTokenError as exc:
            logger.info("bearer token rejected: %s", exc)
            return None
        return identity_from_claims(claims, self.oidc.config.groups_claim)

    @staticmethod
    def carries_own_token(authorization: str) -> bool:
        """Whether a header carries a token Ternakdata issued, rather than the IdP's."""
        token = _bearer_token(authorization)
        return token is not None and is_token(token)


def _bearer_token(authorization: str) -> str | None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"}
    )


def same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    # Browsers send Origin with every POST, PUT, PATCH and DELETE; other clients may not,
    # and they cannot be made to send our cookie by another site.
    if origin is None:
        return True
    return origin == str(request.base_url).rstrip("/")
