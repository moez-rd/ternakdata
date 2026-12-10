import uuid
from typing import Any

from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.connections.models import Connection
from control_plane.targets.models import Target, TargetKind


class Pipeline(Target):
    """What to copy from a connection's source, how, and into which namespace."""

    __tablename__ = "pipelines"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "project_id"],
            ["targets.id", "targets.project_id"],
            ondelete="CASCADE",
        ),
        # RESTRICT: a connection cannot be deleted while a pipeline reads with it.
        ForeignKeyConstraint(
            ["project_id", "connection_id"],
            ["connections.project_id", "connections.id"],
            ondelete="RESTRICT",
        ),
    )
    __mapper_args__ = {
        "polymorphic_identity": TargetKind.PIPELINE,
        "polymorphic_load": "selectin",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column()
    connection_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # What to read, as PipelineSource says for the connection's kind: a PostgreSQL schema
    # and its tables, or a REST API's resources.
    source: Mapped[dict[str, Any]] = mapped_column(JSONB)

    connection: Mapped[Connection] = relationship(
        lazy="joined",
        foreign_keys=[connection_id],
        primaryjoin="Pipeline.connection_id == Connection.id",
    )

    @property
    def table_names(self) -> list[str]:
        """The tables it writes, one per source table or REST resource. Runs may pick some."""
        items = self.source.get("tables") or self.source.get("resources") or []
        return [item["name"] for item in items]
