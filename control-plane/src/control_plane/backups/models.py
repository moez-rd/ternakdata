"""The backup history, and what the backup service says of itself.

The service (backup/) keeps both tables itself, as the PostgreSQL role `backup`, which reaches no
other table. The control plane only reads them, and adds requests to the history. Neither holds a
key or a password."""

import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.users.models import User

# The service says it is still there every 10 seconds; one not seen for this long is gone.
SEEN_WITHIN = timedelta(seconds=30)


class BackupKind(StrEnum):
    BACKUP = "backup"
    CHECK = "check"


class CheckReads(StrEnum):
    # That every file a backup needs is there, in its size.
    STRUCTURE = "structure"
    # The content of the files too.
    ALL = "all"


class BackupStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class BackupCause(StrEnum):
    # A platform admin, in the console or the API.
    PERSON = "person"
    SCHEDULE = "schedule"
    # `docker compose run --rm backup now` or `check`, the installer's too.
    COMMAND = "command"


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(
        kind,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda values: [value.value for value in values],
    )


class BackupItem(Base):
    """A backup or a check, made or tried, or a request for one."""

    __tablename__ = "backup_history"
    __table_args__ = (
        CheckConstraint("(kind = 'check') = (reads IS NOT NULL)", name="only_checks_read"),
    )
    __mapper_args__ = {"eager_defaults": True}

    # A backup's is its id at the destination too.
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    kind: Mapped[BackupKind] = mapped_column(_enum(BackupKind, "kind"))
    reads: Mapped[CheckReads | None] = mapped_column(_enum(CheckReads, "reads"))
    status: Mapped[BackupStatus] = mapped_column(
        _enum(BackupStatus, "status"), default=BackupStatus.QUEUED
    )
    # NULL: not known, of a backup that was only found at the destination.
    cause: Mapped[BackupCause | None] = mapped_column(_enum(BackupCause, "cause"))
    # NULL: nobody did, or a user since deleted.
    asked_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # What a restore brings back, in bytes. Set as soon as the backup is made, so that one that
    # is killed while it checks still counts.
    size: Mapped[int | None] = mapped_column(BigInteger)
    # What it does now, for people. Only while it runs.
    step: Mapped[str | None] = mapped_column(Text)
    # Both safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    warning: Mapped[str | None] = mapped_column(Text)
    # Of the schedule: how many failed one after another, and when the last of them started.
    tries: Mapped[int] = mapped_column(Integer, server_default=text("1"))
    last_try_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Whether the backup is no longer at the destination.
    removed: Mapped[bool] = mapped_column(Boolean, server_default=false())
    # The id of the installation that made it. NULL: it has not started.
    installation: Mapped[str | None] = mapped_column(String(40))
    # Who runs it renews this. Once it ran out, that program is gone.
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    asked_by: Mapped[User | None] = relationship(lazy="joined")


class BackupServiceState(Base):
    """What the backup service last said of itself: one row, or none before its first start."""

    __tablename__ = "backup_service"
    __table_args__ = (CheckConstraint("id = 1", name="one_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    installation: Mapped[str] = mapped_column(String(40))
    # Whether .env names no destination.
    is_off: Mapped[bool] = mapped_column(Boolean)
    # Since when backups are off, or go to this destination.
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # What is wrong in .env, so that no backup can be made.
    settings_error: Mapped[str | None] = mapped_column(Text)
    # As schemas.py has them. NULL, and those of the schedule too: not known, as .env is wrong.
    destination: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    schedule: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str | None] = mapped_column(Text)
    keep_daily: Mapped[int | None] = mapped_column(Integer)
    keep_weekly: Mapped[int | None] = mapped_column(Integer)
    next_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When backups are late, unless one succeeds before.
    late_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    damage: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
