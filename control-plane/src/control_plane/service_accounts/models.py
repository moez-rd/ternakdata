import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    LargeBinary,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base


class UsePermission(Base):
    """Use permission on a service account, which an owner gave to a member of its project:
    a person, or another service account. Owners have it without a row here (access.py)."""

    __tablename__ = "use_permissions"
    __table_args__ = (
        # Both CASCADE: it goes with the account, and with the membership.
        ForeignKeyConstraint(
            ["project_id", "account_id"],
            ["users.project_id", "users.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["project_members.project_id", "project_members.user_id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    account_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[uuid.UUID]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ServiceAccountToken(Base):
    """A token Ternakdata issued to a service account: whoever holds it calls as that account.

    Only its SHA-256 is kept, so the token itself is shown once, when it is made.
    """

    __tablename__ = "service_account_tokens"
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    # Its first characters, to tell it apart in a list: "tdk_Ab3xY9qZ".
    prefix: Mapped[str] = mapped_column(String(12))
    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), unique=True)
    # Who made it. None once that user is removed, or if authentication was off.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # None: never
    # Updated at most once a minute (see tokens.LAST_USED_EVERY).
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
