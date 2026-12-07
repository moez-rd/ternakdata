import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.connections.models import Connection
from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class Pipeline(Base):
    """What to copy from a connection's source, how, and into which namespace."""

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
    # What to read, as PipelineSource says for the connection's kind: a PostgreSQL schema
    # and its tables, or a REST API's resources.
    source: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # CASCADE: a catalog can only be deleted once it is empty, and then nothing is left
    # for its pipelines to keep.
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalogs.id", ondelete="CASCADE"), index=True
    )
    namespace: Mapped[str] = mapped_column(String(63))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    connection: Mapped[Connection] = relationship(lazy="joined")
    catalog: Mapped[Catalog] = relationship(lazy="joined")

    @property
    def table_names(self) -> list[str]:
        """The tables it writes, one per source table or REST resource. Runs may pick some."""
        items = self.source.get("tables") or self.source.get("resources") or []
        return [item["name"] for item in items]

    @property
    def runner_name(self) -> str:
        """The name the runner keeps this pipeline's state under (its cursors). Fixed for
        the pipeline's life: renaming its slug must not make the next run start over."""
        return f"pipeline_{self.id.hex}"
