import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base


class User(Base):
    """Someone allowed into Ternak Data: only registered users get in.

    A person is registered by email, before their first login. At that login the IdP's
    stable id (issuer + subject) is bound to the row, and from then on only that id
    counts, so a later change of email at the IdP does not hand the account to someone
    else. An agent's service account has no email, so it is registered by subject.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email IS NOT NULL OR subject IS NOT NULL", name="email_or_subject"),
        CheckConstraint("(issuer IS NULL) = (subject IS NULL)", name="issuer_with_subject"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        UniqueConstraint("issuer", "subject"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    # Unset until the first login: the invitation is still pending.
    issuer: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(String(255))
    # Copied from the IdP at every login.
    username: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(255))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def pending(self) -> bool:
        """Registered, but has not logged in yet."""
        return self.subject is None
