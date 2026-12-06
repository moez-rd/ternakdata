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
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.connections.models import Connection
from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class Pipeline(Base):
    """Which tables of a connection's database to copy, how, and into which namespace."""

    __tablename__ = "pipelines"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        UniqueConstraint("project_id", "slug"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    # RESTRICT: a connection cannot be deleted while a pipeline reads with it.
    connection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), index=True
    )
    source_schema: Mapped[str] = mapped_column(String(63))
    # CASCADE: a catalog can only be deleted once it is empty, and then nothing is left
    # for its pipelines to keep.
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalogs.id", ondelete="CASCADE"), index=True
    )
    namespace: Mapped[str] = mapped_column(String(63))
    # The tables to copy, as PipelineTable says: name, mode, primary_key, cursor.
    tables: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    connection: Mapped[Connection] = relationship(lazy="joined")
    catalog: Mapped[Catalog] = relationship(lazy="joined")

    @property
    def runner_name(self) -> str:
        """The name the runner keeps this pipeline's state under (its cursors). Fixed for
        the pipeline's life: renaming its slug must not make the next run start over."""
        return f"pipeline_{self.id.hex}"


class RunStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


ACTIVE_STATUSES = (RunStatus.QUEUED, RunStatus.RUNNING)


class Run(Base):
    """One execution of a pipeline, and how it went."""

    __tablename__ = "runs"
    __table_args__ = (
        # At most one queued or running run per pipeline: two at once would write the same
        # tables and the same cursors.
        Index(
            "uq_runs_one_active_per_pipeline",
            "pipeline_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: a pipeline's runs are its history, gone with it.
    pipeline_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("pipelines.id", ondelete="CASCADE"), index=True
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
    # Rows written per table, once the run succeeded: [{"name": ..., "rows": ...}].
    tables: Mapped[list[dict[str, Any]] | None] = mapped_column(JSONB)
    # Why the run failed, safe to show.
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
