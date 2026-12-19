from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# Notified when an environment is queued, with its hash: orchestrators build it at once.
QUEUED_CHANNEL = "environments_queued"


class EnvironmentStatus(StrEnum):
    # Waiting for an orchestrator.
    QUEUED = "queued"
    BUILDING = "building"
    # Runs may mount it.
    READY = "ready"
    # Its build log says why. Publishing the same lockfile again queues it again.
    FAILED = "failed"


class Environment(Base):
    """A lockfile and the packages it installs, built once by an orchestrator.

    The orchestrator claims queued ones, holds them with a lease while it builds, writes
    the build's log, and keeps the result in a Docker volume named by the hash.
    """

    __tablename__ = "environments"
    __mapper_args__ = {"eager_defaults": True}

    # SHA-256 of the lockfile.
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    # What `uv pip compile` gave, wheels only, with their hashes.
    lockfile: Mapped[str] = mapped_column(Text, deferred=True)
    status: Mapped[EnvironmentStatus] = mapped_column(
        Enum(
            EnvironmentStatus,
            name="status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda statuses: [s.value for s in statuses],
        ),
        default=EnvironmentStatus.QUEUED,
    )
    # What the build wrote, as it goes.
    log: Mapped[str] = mapped_column(Text, server_default="", deferred=True)
    # Why the build failed, safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    # The orchestrator building it, and until when it holds it without a heartbeat.
    worker_id: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
