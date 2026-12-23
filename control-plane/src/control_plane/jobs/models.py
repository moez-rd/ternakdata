import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.ids import short_id_column
from control_plane.targets.models import RunParameters, Target


class TriggerKind(StrEnum):
    # At the times a cron pattern gives, in a time zone.
    SCHEDULE = "schedule"
    # Whenever a run of another target succeeds.
    AFTER = "after"


class Job(Base):
    """Runs a target with set parameters: when its triggers say, and again when a run
    fails, as many times as its retries allow.

    The orchestrator fires the triggers and makes the retries; the control plane only
    keeps the definition.
    """

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("retries BETWEEN 0 AND 10", name="retries_range"),
        CheckConstraint("retry_delay_seconds BETWEEN 0 AND 86400", name="retry_delay_range"),
        Index("uq_jobs_project_id_name", "project_id", text("lower(display_name)"), unique=True),
        UniqueConstraint("project_id", "id"),
        # Fixed for the job's life, enforced within the same project. CASCADE: a job is
        # nothing without its target.
        ForeignKeyConstraint(
            ["project_id", "target_id"],
            ["targets.project_id", "targets.id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    target_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # What each run does: the run request of its target (IngestionRunRequest, or that of the
    # transformation's kind), or the parameters of its script (ScriptParameter).
    parameters: Mapped[RunParameters] = mapped_column(JSONB, default=dict)
    # How many times a failed run is tried again, and how long after it failed.
    retries: Mapped[int] = mapped_column(Integer, default=0)
    retry_delay_seconds: Mapped[int] = mapped_column(Integer, default=60)
    # A disabled job's triggers do not fire, and its failed runs are not tried again.
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    target: Mapped[Target] = relationship(
        lazy="joined",
        foreign_keys=[target_id],
        primaryjoin="Job.target_id == Target.id",
    )
    triggers: Mapped[list[JobTrigger]] = relationship(
        lazy="selectin",
        cascade="all, delete-orphan",
        order_by="JobTrigger.created_at, JobTrigger.id",
        foreign_keys="JobTrigger.job_id",
        primaryjoin="Job.id == JobTrigger.job_id",
    )


class JobTrigger(Base):
    """When a job runs: on a schedule, or after a run of another target succeeds."""

    __tablename__ = "job_triggers"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'schedule' AND cron IS NOT NULL AND timezone IS NOT NULL"
            " AND after_target_id IS NULL)"
            " OR (kind = 'after' AND cron IS NULL AND timezone IS NULL AND next_run_at IS NULL"
            " AND after_target_id IS NOT NULL)",
            name="kind_fields",
        ),
        ForeignKeyConstraint(
            ["project_id", "job_id"],
            ["jobs.project_id", "jobs.id"],
            ondelete="CASCADE",
        ),
        # Enforces same-project upstream target. CASCADE: the trigger goes with its target
        # when a whole catalog is deleted (the services refuse deleting a target directly
        # while a trigger points at it).
        ForeignKeyConstraint(
            ["project_id", "after_target_id"],
            ["targets.project_id", "targets.id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column()
    job_id: Mapped[uuid.UUID] = mapped_column(index=True)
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
    after_target_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    after_target: Mapped[Target | None] = relationship(
        lazy="joined",
        foreign_keys=[after_target_id],
        primaryjoin="JobTrigger.after_target_id == Target.id",
    )
