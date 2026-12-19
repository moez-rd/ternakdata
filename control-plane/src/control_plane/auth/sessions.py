"""Console login sessions, kept in the database (the browser only holds a random id).

Kept server side so that logging out really ends a session, and so the browser
never holds an IdP token (the backend-for-frontend pattern).
"""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import ARRAY, DateTime, ForeignKey, String, Text, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.users.models import User

SESSION_COOKIE = "ternakdata_session"


class UserSession(Base):
    __tablename__ = "user_sessions"

    # SHA-256 of the cookie value: a database leak does not hand out live sessions.
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # CASCADE: removing a user logs them out everywhere.
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    # From the ID token at login; groups only change with a new login.
    groups: Mapped[list[str]] = mapped_column(ARRAY(Text))
    # Sent back to the IdP on logout, so it ends its own session too.
    id_token: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


async def create_session(
    db: AsyncSession, user: User, groups: tuple[str, ...], id_token: str, lifetime: timedelta
) -> str:
    """Stores a new session and returns the value for the session cookie."""
    now = datetime.now(UTC)
    await delete_expired_sessions(db, now)
    token = secrets.token_urlsafe(32)
    db.add(
        UserSession(
            id=_hash(token),
            user_id=user.id,
            groups=list(groups),
            id_token=id_token,
            expires_at=now + lifetime,
        )
    )
    await db.commit()
    return token


async def delete_expired_sessions(db: AsyncSession, before: datetime) -> None:
    """Removes sessions whose expiration has passed."""
    await db.execute(delete(UserSession).where(UserSession.expires_at < before))


async def find_session(db: AsyncSession, token: str) -> tuple[UserSession, User] | None:
    """The session for a cookie value and its user, unless it does not exist or has run out.

    The user is read fresh on every request, so a change of their access counts at once.
    """
    row = (
        await db.execute(
            select(UserSession, User)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.id == _hash(token), UserSession.expires_at > datetime.now(UTC))
        )
    ).one_or_none()
    return (row[0], row[1]) if row is not None else None


async def end_session(db: AsyncSession, token: str) -> UserSession | None:
    """Deletes the session; returns it, so its ID token can be sent to the IdP."""
    session = await db.get(UserSession, _hash(token))
    if session is not None:
        await db.delete(session)
        await db.commit()
    return session


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
