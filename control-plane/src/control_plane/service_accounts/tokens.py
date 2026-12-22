"""Tokens Ternakdata issues to service accounts: made here, and checked at every request."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.service_accounts.models import ServiceAccountToken
from control_plane.users.models import User

# Tells our tokens apart from the IdP's, and lets secret scanners recognise them.
TOKEN_PREFIX = "tdk_"
LAST_USED_EVERY = timedelta(minutes=1)


def new_token() -> str:
    """A new token: the prefix and 32 random bytes."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def is_token(value: str) -> bool:
    return value.startswith(TOKEN_PREFIX)


def token_hash(token: str) -> bytes:
    # The token is random enough that a fast hash is safe: there is nothing to guess.
    return hashlib.sha256(token.encode()).digest()


async def token_user(db: AsyncSession, token: str) -> User | None:
    """The service account a token belongs to, or None if the token is unknown, revoked or
    expired, or the account is disabled.

    Looked up at every request, so revoking a token or disabling its account takes effect
    at once.
    """
    row = (
        await db.execute(
            select(ServiceAccountToken, User)
            .join(User, User.id == ServiceAccountToken.user_id)
            .where(
                ServiceAccountToken.token_hash == token_hash(token),
                ServiceAccountToken.revoked_at.is_(None),
                User.enabled,
            )
        )
    ).first()
    if row is None:
        return None
    found, user = row
    now = datetime.now(UTC)
    if found.expires_at is not None and found.expires_at <= now:
        return None
    if found.last_used_at is None or now - found.last_used_at >= LAST_USED_EVERY:
        found.last_used_at = now
        await db.commit()
    return user
