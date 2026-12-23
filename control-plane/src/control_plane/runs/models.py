import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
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
from control_plane.targets.models import RunParameters, Target
from control_plane.users.models import User


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING)


class RunCause(StrEnum):
    # Run now: someone asked, in the console, the API or MCP.
    MANUAL = "manual"
    # A job's schedule.
    SCHEDULE = "schedule"
    # A job's after trigger: a run of another target succeeded.
    AFTER = "after"
    # A job's run failed and is tried again.
    RETRY = "retry"


# The channels the orchestrator listens on. The payload is the run's id.
QUEUED_CHANNEL = "runs_queued"
CANCEL_CHANNEL = "runs_cancel"


# A run that started and ended, whose changes to catalogs nobody checked yet.
ACCESS_TO_CHECK = "started_at IS NOT NULL AND finished_at IS NOT NULL AND NOT access_checked"


def _one_per_target(status: str) -> Index:
    return Index(
        f"uq_runs_one_{status}_per_target",
        "target_id",
        unique=True,
        postgresql_where=text(f"status = '{status}'"),
    )


class Run(Base):
    """One execution of a target, and how it went.

    The control plane queues runs; the orchestrator claims them, runs the target's runner
    and records the outcome. A run is the orchestrator's while it holds the lease, which
    it renews as long as the run goes on.
    """

    __tablename__ = "runs"
    __table_args__ = (
        # One run at a time per target: two at once would write the same tables (and,
        # for an ingestion, the same cursors). One more may wait its turn; anything asked
        # while one already waits is that one.
        _one_per_target("running"),
        _one_per_target("queued"),
        # CASCADE: a version goes only with its target, and its runs with it.
        ForeignKeyConstraint(
            ["target_id", "code_version"],
            ["target_versions.target_id", "target_versions.number"],
            ondelete="CASCADE",
        ),
        Index("ix_runs_access_to_check", "id", postgresql_where=text(ACCESS_TO_CHECK)),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: a target's runs are its history.
    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("targets.id", ondelete="CASCADE"), index=True
    )
    # The job it ran for. NULL: Run now on the target itself, or a job since deleted.
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("jobs.id", ondelete="SET NULL"), index=True
    )
    cause: Mapped[RunCause] = mapped_column(
        Enum(
            RunCause,
            name="cause",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda causes: [c.value for c in causes],
        ),
        default=RunCause.MANUAL,
    )
    # The run that led to this one: for after, the upstream run that succeeded; for a
    # retry, the attempt that failed.
    cause_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("runs.id", ondelete="SET NULL")
    )
    # Who asked for it with Run now, of the target or of a job. NULL: a job's trigger or
    # retry, or a user since deleted.
    started_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    # The service account it runs as: its target's when the run starts. NULL: it has not
    # started (nor has started_at), or the account was deleted since.
    run_as_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # 1, then 2 for the first retry, and so on.
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    # A retry waits in the queue until then.
    not_before: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[RunStatus] = mapped_column(
        Enum(
            RunStatus,
            name="status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda statuses: [s.value for s in statuses],
        ),
        default=RunStatus.QUEUED,
    )
    # The version of its code the run runs, for a target whose code is published
    # from a workspace: the latest one when the run starts.
    code_version: Mapped[int | None] = mapped_column(Integer)
    # The file the run runs, as a path in its code: its version's, or for code from Git its
    # target's when the run starts. NULL until then, and for a target that runs no one file.
    main_file: Mapped[str | None] = mapped_column(Text)
    # What this run was asked to do: an ingestion's tables, a transformation's dbt command and
    # selection, the values of a script's parameters.
    parameters: Mapped[RunParameters] = mapped_column(JSONB, default=dict)
    # What the runner reported about its work, as it gave it: the orchestrator does not look
    # into it. The API reads it by the target's family (runs/schemas.py).
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Why the run failed, safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    # Why the run could not start, when its account misses a grant. The control plane records it
    # beside `error`, which only people who see the run's details get: this holds no data.
    missing_grant: Mapped[str | None] = mapped_column(Text)
    # The orchestrator worker running it, and until when it holds the run unless it
    # renews the lease. A run whose lease ran out is lost.
    worker_id: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when someone asks to stop a running run; the orchestrator stops it.
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Whether access to what it created was put right after it ended (grants/after_runs.py).
    # The orchestrator queues runs too, without it.
    access_checked: Mapped[bool] = mapped_column(server_default=false())

    target: Mapped[Target] = relationship(lazy="joined")
    started_by: Mapped[User | None] = relationship(lazy="joined", foreign_keys=[started_by_id])
    run_as: Mapped[User | None] = relationship(lazy="joined", foreign_keys=[run_as_id])

    @property
    def keeps_output(self) -> bool:
        """Whether it keeps an output (runs/outputs.py): a run of a notebook does."""
        return self.main_file is not None and self.main_file.endswith(".ipynb")


class RunLog(Base):
    """What the runner wrote to stderr, in chunks, in order. The orchestrator writes
    them while the run goes on, up to a limit per run."""

    __tablename__ = "run_logs"

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
