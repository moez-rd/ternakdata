import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base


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


def _one_per_target(status: str) -> tuple[Index, Index]:
    where = text(f"status = '{status}'")
    return (
        Index(
            f"uq_runs_one_{status}_per_pipeline", "pipeline_id", unique=True, postgresql_where=where
        ),
        Index(
            f"uq_runs_one_{status}_per_transformation",
            "transformation_id",
            unique=True,
            postgresql_where=where,
        ),
    )


class Run(Base):
    """One execution of a target, a pipeline or a transformation, and how it went.

    The control plane queues runs; the orchestrator claims them, runs the target's runner
    and records the outcome. A run is the orchestrator's while it holds the lease, which
    it renews as long as the run goes on.
    """

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("num_nonnulls(pipeline_id, transformation_id) = 1", name="one_target"),
        # One run at a time per target: two at once would write the same tables (and,
        # for a pipeline, the same cursors). One more may wait its turn; anything asked
        # while one already waits is that one.
        *_one_per_target("running"),
        *_one_per_target("queued"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # The target: exactly one of these. CASCADE: a target's runs are its history.
    pipeline_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    transformation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transformations.id", ondelete="CASCADE"), index=True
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
    # What this run was asked to do, as the target's RunParameters say: a pipeline's
    # tables, a transformation's dbt command and selection.
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # A pipeline's run: rows written per table, once it succeeded: [{"name", "rows"}].
    tables: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # A transformation's run: the commit it used, and how each node went, as the dbt
    # runner reports them: [{"name", "kind", "status", "seconds", "message", "relation"}].
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    nodes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Why the run failed, safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    # The orchestrator worker running it, and until when it holds the run unless it
    # renews the lease. A run whose lease ran out is lost.
    worker_id: Mapped[str | None] = mapped_column(String(100))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when someone asks to stop a running run; the orchestrator stops it.
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
