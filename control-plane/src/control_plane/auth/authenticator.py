"""Finds out who is calling, for the API, the MCP server and the console."""

from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import OidcClient
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.auth.sessions import find_session
from control_plane.errors import ForbiddenError
from control_plane.oauth.tokens import access_user, is_access_token
from control_plane.service_accounts.tokens import is_token, token_user
from control_plane.users.admission import principal_of

# Methods that change something: a cookie alone is not enough for them (see `authenticate_api`).
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class UnauthenticatedError(Exception):
    """The caller did not prove who they are. `invalid_token` is True when a token was
    sent and rejected, and False when no credential was sent."""

    def __init__(self, detail: str, *, invalid_token: bool = False) -> None:
        super().__init__(detail)
        self.detail = detail
        self.invalid_token = invalid_token


class Authenticator:
    """Resolves the caller for the REST API and the MCP server.

    REST accepts a session cookie (the console) or a service account's `tdk_` token. MCP
    accepts an agent's `tdo_` access token (bound to the MCP server URL) or a service
    account's `tdk_` token. The IdP's tokens are not accepted anywhere else.

    Without an OIDC client authentication is off: callers resolve to LOCAL_PRINCIPAL,
    except when they send a `tdk_` token, which is still checked so service accounts can
    be tried out without an IdP.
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

    async def authenticate_api(
        self,
        db: AsyncSession,
        *,
        authorization: str | None,
        session_cookie: str | None,
        method: str,
        origin: str | None,
        base_url: str,
    ) -> Principal:
        """The REST caller, or UnauthenticatedError (401) / ForbiddenError (403)."""
        # A bearer token wins over a cookie: a rejected token is not retried as a cookie.
        token = _bearer_token(authorization)
        if authorization is not None and (self.enabled or (token is not None and is_token(token))):
            return await self._from_service_account_token(db, token)
        if not self.enabled:
            return LOCAL_PRINCIPAL

        found = await find_session(db, session_cookie) if session_cookie else None
        if found is None:
            raise UnauthenticatedError("Not logged in")
        # The browser sends the cookie with any request to us, also one that another site
        # makes it send. SameSite=Lax stops other sites; this also stops other origins on
        # the same site (another port on localhost, a sibling subdomain).
        if method in UNSAFE_METHODS and not same_origin(origin, base_url):
            raise ForbiddenError("Cross-origin request refused")
        session, user = found
        return principal_of(user, tuple(session.groups))

    async def authenticate_mcp(
        self,
        db: AsyncSession,
        *,
        authorization: str | None,
        resource: str,
    ) -> Principal:
        """The MCP caller, or UnauthenticatedError (401)."""
        token = _bearer_token(authorization)
        if token is not None and is_access_token(token):
            user = await access_user(db, token, resource)
            if user is None:
                raise UnauthenticatedError(
                    "Sign in to Ternakdata: a valid access token is required",
                    invalid_token=True,
                )
            return principal_of(user, ())
        if token is not None and is_token(token):
            return await self._from_service_account_token(db, token)
        if not self.enabled:
            return LOCAL_PRINCIPAL
        raise UnauthenticatedError(
            "Sign in to Ternakdata: a valid access token is required",
            invalid_token=authorization is not None,
        )

    async def _from_service_account_token(self, db: AsyncSession, token: str | None) -> Principal:
        if token is None or not is_token(token):
            raise UnauthenticatedError("Send a service account token (tdk_…)", invalid_token=True)
        user = await token_user(db, token)
        if user is None:
            raise UnauthenticatedError(
                "Invalid, expired or revoked token, or its service account is disabled",
                invalid_token=True,
            )
        return principal_of(user, ())


def _bearer_token(authorization: str | None) -> str | None:
    if authorization is None:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        return None
    return token.strip()


def same_origin(origin: str | None, base_url: str) -> bool:
    # Browsers send Origin with every POST, PUT, PATCH and DELETE; other clients may not,
    # and they cannot be made to send our cookie by another site.
    if origin is None:
        return True
    return origin == base_url.rstrip("/")
