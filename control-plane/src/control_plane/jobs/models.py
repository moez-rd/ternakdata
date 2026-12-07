import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.pipelines.models import Pipeline
from control_plane.projects.models import SLUG_PATTERN
from control_plane.transformations.models import Transformation


class TriggerKind(StrEnum):
    # At the times a cron pattern gives, in a time zone.
    SCHEDULE = "schedule"
    # Whenever a run of another target succeeds.
    AFTER = "after"


class Job(Base):
    """Runs a target, a pipeline or a transformation, with set parameters: when its
    triggers say, and again when a run fails, as many times as its retries allow.

    The orchestrator fires the triggers and makes the retries; the control plane only
    keeps the definition.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        CheckConstraint("num_nonnulls(pipeline_id, transformation_id) = 1", name="one_target"),
        CheckConstraint("retries BETWEEN 0 AND 10", name="retries_range"),
        CheckConstraint("retry_delay_seconds BETWEEN 0 AND 86400", name="retry_delay_range"),
        UniqueConstraint("project_id", "slug"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    # The target: exactly one of these, fixed for the job's life. CASCADE: a job is
    # nothing without its target.
    pipeline_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    transformation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transformations.id", ondelete="CASCADE"), index=True
    )
    # What each run does, as the target's run request says (PipelineRunRequest or
    # TransformationRunRequest).
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # How many times a failed run is tried again, and how long after it failed.
    retries: Mapped[int] = mapped_column(Integer, default=0)
    retry_delay_seconds: Mapped[int] = mapped_column(Integer, default=60)
    # A disabled job's triggers do not fire, and its failed runs are not tried again.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    pipeline: Mapped[Pipeline | None] = relationship(lazy="joined")
    transformation: Mapped[Transformation | None] = relationship(lazy="joined")
    triggers: Mapped[list[JobTrigger]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="JobTrigger.created_at, JobTrigger.id",
    )


class JobTrigger(Base):
    """When a job runs: on a schedule, or after a run of another target succeeds."""

    __tablename__ = "job_triggers"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'schedule' AND cron IS NOT NULL AND timezone IS NOT NULL"
            " AND num_nonnulls(after_pipeline_id, after_transformation_id) = 0)"
            " OR (kind = 'after' AND cron IS NULL AND timezone IS NULL AND next_run_at IS NULL"
            " AND num_nonnulls(after_pipeline_id, after_transformation_id) = 1)",
            name="kind_fields",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    job_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[TriggerKind] = mapped_column(
        Enum(
            TriggerKind,
            name="kind",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda kinds: [k.value for k in kinds],
        )
    )
    # A schedule: a five-field cron pattern or an alias such as @daily, read in the time
    # zone. The orchestrator sets when it fires next; NULL until it has (a new or changed
    # schedule, or a job enabled again), so it never fires for times already past.
    cron: Mapped[str | None] = mapped_column(String(100))
    timezone: Mapped[str | None] = mapped_column(String(64))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # After: the target whose successful runs start this job. CASCADE: the trigger goes
    # with it (the services refuse to delete a target while a trigger points at it, but
    # deleting a whole catalog takes its targets and these triggers together).
    after_pipeline_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
    )
    after_transformation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("transformations.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    after_pipeline: Mapped[Pipeline | None] = relationship(lazy="joined")
    after_transformation: Mapped[Transformation | None] = relationship(lazy="joined")
