import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.ids import short_id_column

# A service account's name, unique in its project.
NAME_PATTERN = r"^[a-z][a-z0-9-]{1,38}[a-z0-9]$"


class User(Base):
    """Someone allowed into Ternakdata: only registered users get in.

    A person is registered by email, before their first login. At that login the IdP's
    stable id (issuer + subject) is bound to the row, and from then on only that id
    counts, so a later change of email at the IdP does not hand the account to someone
    else.

    A service account (an app or a scheduled job) has no email but a name, and belongs to a
    project. It calls with tokens Ternakdata issued it (service_accounts). It never logs in,
    so it has no subject.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("(email IS NULL) = (name IS NOT NULL)", name="email_or_name"),
        CheckConstraint(
            "(email IS NULL) = (project_id IS NOT NULL)", name="only_service_accounts_have_projects"
        ),
        CheckConstraint(
            "NOT is_platform_admin OR email IS NOT NULL", name="only_people_are_platform_admins"
        ),
        CheckConstraint("enabled OR email IS NULL", name="only_service_accounts_are_disabled"),
        CheckConstraint(f"name ~ '{NAME_PATTERN}'", name="name_format"),
        CheckConstraint("(issuer IS NULL) = (subject IS NULL)", name="issuer_with_subject"),
        CheckConstraint("subject IS NULL OR email IS NOT NULL", name="only_people_have_subjects"),
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        UniqueConstraint("issuer", "subject"),
        UniqueConstraint("project_id", "name"),
        # What targets and query endpoints refer to, so that they run as a service account of
        # their own project.
        UniqueConstraint("project_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    short_id: Mapped[str] = short_id_column()
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    # Both are a service account's only. CASCADE: it goes with its project.
    name: Mapped[str | None] = mapped_column(String(40))
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE")
    )
    # A person's are unset until the first login: the invitation is still pending.
    issuer: Mapped[str | None] = mapped_column(String(255))
    subject: Mapped[str | None] = mapped_column(String(255))
    # Copied from the IdP at every login.
    username: Mapped[str | None] = mapped_column(String(255))
    display_name: Mapped[str | None] = mapped_column(String(255))
    picture: Mapped[str | None] = mapped_column(String(2048))
    is_platform_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    # False: a service account an owner disabled. Its tokens are refused until it is enabled.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def is_service_account(self) -> bool:
        return self.email is None

    @property
    def pending(self) -> bool:
        """A person registered who has not logged in yet."""
        return self.email is not None and self.subject is None
