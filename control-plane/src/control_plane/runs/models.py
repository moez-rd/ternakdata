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


ACTIVE_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING)

_ACTIVE = text("status IN ('queued', 'running')")


class Run(Base):
    """One execution of a job, a pipeline or a transformation, and how it went."""

    __tablename__ = "runs"
    __table_args__ = (
        CheckConstraint("num_nonnulls(pipeline_id, transformation_id) = 1", name="one_job"),
        # At most one queued or running run per job: two at once would write the same
        # tables (and, for a pipeline, the same cursors).
        Index(
            "uq_runs_one_active_per_pipeline",
            "pipeline_id",
            unique=True,
            postgresql_where=_ACTIVE,
        ),
        Index(
            "uq_runs_one_active_per_transformation",
            "transformation_id",
            unique=True,
            postgresql_where=_ACTIVE,
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # The job the run belongs to: exactly one of these. CASCADE: a job's runs are its
    # history, gone with it.
    pipeline_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    transformation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transformations.id", ondelete="CASCADE"), index=True
    )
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
    # A pipeline's run: rows written per table, once it succeeded: [{"name", "rows"}].
    tables: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # A transformation's run: the commit it used, and how each node went, as the dbt
    # runner reports them: [{"name", "kind", "status", "seconds", "message", "relation"}].
    commit_sha: Mapped[str | None] = mapped_column(String(40))
    nodes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Why the run failed, safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
