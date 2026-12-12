"""Codes and tokens of the authorization server: made here, checked at every request.

Access tokens and refresh tokens are opaque and only Ternakdata checks them, so only
their SHA-256 is kept and revoking takes effect at once. A refresh token is used once:
each use returns a new pair, and using one again revokes every token of its app (it
was copied).
"""

import base64
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.oauth.models import Authorization, ConnectedApp, OAuthToken, TokenKind
from control_plane.users.models import User

# Tell our tokens apart from each other and from `tdk_` tokens, for people and scanners.
ACCESS_PREFIX = "tdo_"
REFRESH_PREFIX = "tdr_"
ACCESS_LIFETIME = timedelta(hours=1)
# A refresh token expires after this long unused; each use starts a new period.
REFRESH_LIFETIME = timedelta(days=30)
# From the consent page's opening to the decision, and from the decision to the token.
CONSENT_TIMEOUT = timedelta(minutes=10)
CODE_LIFETIME = timedelta(minutes=5)
LAST_USED_EVERY = timedelta(minutes=1)
# The only scope: everything the person may do, through the MCP server.
SCOPE = "mcp"


class GrantError(Exception):
    """A token request refused with an OAuth error code (RFC 6749, section 5.2)."""

    def __init__(self, error: str, description: str) -> None:
        super().__init__(description)
        self.error = error
        self.description = description


@dataclass(frozen=True)
class TokenPair:
    access_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_in: int


def new_secret(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(32)


def secret_hash(secret: str) -> bytes:
    # Random enough that a fast hash is safe: there is nothing to guess.
    return hashlib.sha256(secret.encode()).digest()


def is_access_token(value: str) -> bool:
    return value.startswith(ACCESS_PREFIX)


def code_challenge(verifier: str) -> str:
    """PKCE S256 (RFC 7636): what the client sent at the start, from what it sends now."""
    digest = hashlib.sha256(verifier.encode("ascii", errors="replace")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


async def issue_code(db: AsyncSession, authorization: Authorization) -> str:
    """Approves `authorization`: returns the code, single use, valid for CODE_LIFETIME."""
    code = new_secret()
    authorization.code_hash = secret_hash(code)
    authorization.expires_at = datetime.now(UTC) + CODE_LIFETIME
    await db.commit()
    return code


async def exchange_code(
    db: AsyncSession,
    *,
    client_id: str,
    code: str,
    redirect_uri: str,
    verifier: str,
    resource: str | None,
) -> TokenPair:
    """Trades a code in for tokens. The code is gone afterwards, whatever the outcome."""
    now = datetime.now(UTC)
    # Found by deleting it: of two tries at once, only one gets it.
    authorization = await db.scalar(
        delete(Authorization)
        .where(Authorization.code_hash == secret_hash(code))
        .returning(Authorization)
    )
    await db.commit()
    if authorization is None or authorization.expires_at <= now:
        raise GrantError("invalid_grant", "The code is not valid, was used, or has expired")
    if authorization.client_id != client_id:
        raise GrantError("invalid_grant", "The code was issued to another client")
    if authorization.redirect_uri != redirect_uri:
        raise GrantError("invalid_grant", "redirect_uri differs from the authorization request")
    if not hmac.compare_digest(code_challenge(verifier), authorization.code_challenge):
        raise GrantError("invalid_grant", "code_verifier does not match the code_challenge")
    if resource is not None and resource != authorization.resource:
        raise GrantError("invalid_target", "resource differs from the authorization request")
    app = await db.scalar(
        select(ConnectedApp).where(
            ConnectedApp.user_id == authorization.user_id,
            ConnectedApp.client_id == client_id,
        )
    )
    if app is None:
        raise GrantError("invalid_grant", "The app was disconnected")
    return await _issue_pair(db, app, authorization.resource, now)


async def refresh(
    db: AsyncSession, *, client_id: str, token: str, resource: str | None
) -> TokenPair:
    """Trades a refresh token in for a new pair."""
    now = datetime.now(UTC)
    # Locked: a second use at the same time waits, then counts as reuse.
    row = await db.scalar(
        select(OAuthToken)
        .where(OAuthToken.token_hash == secret_hash(token), OAuthToken.kind == TokenKind.REFRESH)
        .with_for_update()
    )
    if row is None or row.expires_at <= now:
        raise GrantError("invalid_grant", "The refresh token is not valid or has expired")
    app = await db.get(ConnectedApp, row.app_id)
    if app is None or app.client_id != client_id:
        raise GrantError("invalid_grant", "The refresh token was issued to another client")
    if row.used_at is not None:
        # Used twice: someone else holds a copy. Sign the app out everywhere.
        await db.execute(delete(OAuthToken).where(OAuthToken.app_id == app.id))
        await db.commit()
        raise GrantError("invalid_grant", "The refresh token was already used")
    if resource is not None and resource != row.resource:
        raise GrantError("invalid_target", "resource differs from the refresh token's")
    row.used_at = now
    return await _issue_pair(db, app, row.resource, now)


async def access_user(db: AsyncSession, token: str, resource: str) -> User | None:
    """The person an access token acts for at `resource`, or None if it is unknown,
    expired, disconnected, or for another resource."""
    row = (
        await db.execute(
            select(OAuthToken, ConnectedApp, User)
            .join(ConnectedApp, ConnectedApp.id == OAuthToken.app_id)
            .join(User, User.id == ConnectedApp.user_id)
            .where(
                OAuthToken.token_hash == secret_hash(token),
                OAuthToken.kind == TokenKind.ACCESS,
            )
        )
    ).first()
    if row is None:
        return None
    found, app, user = row
    now = datetime.now(UTC)
    if found.expires_at <= now or found.resource != resource:
        return None
    if app.last_used_at is None or now - app.last_used_at >= LAST_USED_EVERY:
        app.last_used_at = now
        await db.commit()
    return user


async def delete_expired(db: AsyncSession, now: datetime) -> None:
    """Removes codes, consent requests and tokens that ran out. Not committed."""
    await db.execute(delete(Authorization).where(Authorization.expires_at <= now))
    await db.execute(delete(OAuthToken).where(OAuthToken.expires_at <= now))


async def _issue_pair(
    db: AsyncSession, app: ConnectedApp, resource: str, now: datetime
) -> TokenPair:
    await delete_expired(db, now)
    access, refresh_token = new_secret(ACCESS_PREFIX), new_secret(REFRESH_PREFIX)
    db.add_all(
        [
            OAuthToken(
                token_hash=secret_hash(access),
                app_id=app.id,
                kind=TokenKind.ACCESS,
                resource=resource,
                expires_at=now + ACCESS_LIFETIME,
            ),
            OAuthToken(
                token_hash=secret_hash(refresh_token),
                app_id=app.id,
                kind=TokenKind.REFRESH,
                resource=resource,
                expires_at=now + REFRESH_LIFETIME,
            ),
        ]
    )
    app.last_used_at = now
    await db.commit()
    return TokenPair(access, refresh_token, int(ACCESS_LIFETIME.total_seconds()))
