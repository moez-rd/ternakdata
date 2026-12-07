import hashlib
import re
import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# A service account's name: what project owners type to add it.
NAME_PATTERN = r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$"


class User(Base):
    """Someone allowed into Ternakdata: only registered users get in.

    A person is registered by email, before their first login. At that login the IdP's
    stable id (issuer + subject) is bound to the row, and from then on only that id
    counts, so a later change of email at the IdP does not hand the account to someone
    else.

    A service account (an app, a scheduled job, an AI agent) has no email but a name. It
    calls with tokens from the IdP (client credentials) if it has a subject, with tokens
    Ternakdata issued it (service_accounts), or both.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("(email IS NULL) = (name IS NOT NULL)", name="email_or_name"),
        CheckConstraint(f"name ~ '{NAME_PATTERN}'", name="name_format"),
        CheckConstraint("(issuer IS NULL) = (subject IS NULL)", name="issuer_with_subject"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        UniqueConstraint("issuer", "subject"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    name: Mapped[str | None] = mapped_column(String(40), unique=True)
    # A person's are unset until the first login: the invitation is still pending.
    issuer: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(String(255))
    # Copied from the IdP at every login.
    username: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(255))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_service_account(self) -> bool:
        return self.email is None

    @property
    def pending(self) -> bool:
        """A person registered who has not logged in yet."""
        return self.email is not None and self.subject is None


def name_from(text: str) -> str | None:
    """A service account name made from other text, such as an IdP username, or None.

    "Service Account ternakdata_agent" becomes "service-account-ternakdata-agent".
    """
    name = re.sub(r"[^a-z0-9]+", "-", text.lower())
    name = re.sub(r"^[^a-z]+", "", name)[:40].rstrip("-")
    return name if re.fullmatch(NAME_PATTERN, name) else None


def default_name(subject: str) -> str:
    """The name of a service account registered by its subject, until it has a better one."""
    return name_from(f"sa-{subject}") or "sa-" + hashlib.sha256(subject.encode()).hexdigest()[:16]
