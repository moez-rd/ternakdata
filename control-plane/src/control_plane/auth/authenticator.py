"""Finds out who is calling, for the API, the MCP server and the console."""

import logging
import time
from collections.abc import AsyncGenerator
from datetime import timedelta

import anyio
import httpx
from fastapi import HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import InvalidTokenError, OidcClient, ServiceToken
from control_plane.auth.principal import (
    LOCAL_PRINCIPAL,
    Identity,
    Principal,
    identity_from_claims,
)
from control_plane.auth.sessions import find_session
from control_plane.users.admission import admit, principal_of

logger = logging.getLogger(__name__)

SESSION_COOKIE = "ternakdata_session"
# Methods that change something: a cookie alone is not enough for them (see `authenticate`).
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
NOT_REGISTERED = "This identity is not registered in Ternak Data"


class Authenticator:
    """Who is calling: from a bearer token (API clients, agents) or a session cookie (console).

    Without an OIDC client authentication is off: every caller is LOCAL_PRINCIPAL.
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
        if self.oidc is None:
            return LOCAL_PRINCIPAL

        # A bearer token wins over a cookie: a rejected token is not retried as a cookie.
        authorization = request.headers.get("authorization")
        if authorization is not None:
            return await self.from_bearer(db, authorization)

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
        if self.oidc is None:
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token:
            return None
        try:
            claims = await self.oidc.verify_access_token(token.strip())
        except InvalidTokenError as exc:
            logger.info("bearer token rejected: %s", exc)
            return None
        return identity_from_claims(claims, self.oidc.config.groups_claim)


class ServiceTokenAuth(httpx.Auth):
    """Sends the control plane's own token (client credentials) with every request.

    For services that trust the same IdP, such as Lakekeeper. The token is reused
    until shortly before it expires, and fetched again if the service rejects it.
    """

    # Fetch a new token this long before the old one expires, in seconds.
    MARGIN = 30

    def __init__(self, oidc: OidcClient, scope: str | None = None) -> None:
        self._oidc = oidc
        self._scope = scope
        self._token: ServiceToken | None = None
        self._lock = anyio.Lock()

    async def token(self, valid_for: float = MARGIN) -> str:
        """The token, renewed first unless it stays valid for `valid_for` seconds.

        For services that keep a token for a while, such as the query engine. The IdP
        decides how long a token lasts, so a new one may still last less.
        """
        async with self._lock:
            if self._token is None or self._token.expires_at - valid_for <= time.monotonic():
                self._token = await self._oidc.service_token(self._scope)
            return self._token.value

    async def async_auth_flow(
        self, request: httpx.Request
    ) -> AsyncGenerator[httpx.Request, httpx.Response]:
        request.headers["Authorization"] = f"Bearer {await self.token()}"
        response = yield request
        if response.status_code == httpx.codes.UNAUTHORIZED:
            request.headers["Authorization"] = f"Bearer {await self._renew()}"
            yield request

    async def _renew(self) -> str:
        async with self._lock:
            self._token = await self._oidc.service_token(self._scope)
            return self._token.value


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
