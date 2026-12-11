import uuid
from typing import Any

from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.connections.models import Connection
from control_plane.targets.models import Target, TargetKind
from ternakdata_connectors.registry import connector


class Ingestion(Target):
    """What to copy from a connection's source, how, and into which namespace."""

    __tablename__ = "ingestions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "project_id"],
            ["targets.id", "targets.project_id"],
            ondelete="CASCADE",
        ),
        # RESTRICT: a connection cannot be deleted while an ingestion reads with it.
        ForeignKeyConstraint(
            ["project_id", "connection_id"],
            ["connections.project_id", "connections.id"],
            ondelete="RESTRICT",
        ),
    )
    __mapper_args__ = {
        "polymorphic_identity": TargetKind.INGESTION,
        "polymorphic_load": "selectin",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column()
    connection_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # What to read, as the Source of the connection's connector says, without the kind:
    # a PostgreSQL schema and its tables, a REST API's resources, ...
    source: Mapped[dict[str, Any]] = mapped_column(JSONB)

    connection: Mapped[Connection] = relationship(
        lazy="joined",
        foreign_keys=[connection_id],
        primaryjoin="Ingestion.connection_id == Connection.id",
    )

    @property
    def table_names(self) -> list[str]:
        """The tables it writes, one per item of its source. Runs may pick some."""
        return connector(self.connection.kind).source.model_validate(self.source).table_names
