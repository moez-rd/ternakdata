import uuid
from typing import Any

from sqlalchemy import ForeignKey, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.connections.models import Connection
from control_plane.targets.models import Target, TargetKind
from control_plane.volumes.models import Volume
from ternakdata_connectors.registry import connector


class Ingestion(Target):
    """What to copy from a connection's source, how, and where to: tables of its namespace,
    or for a connector that reads files, a folder of a volume in that namespace."""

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
    # The volume files are copied into, in the target's catalog and namespace; None for
    # tables. NO ACTION: a volume cannot be deleted while an ingestion copies into it,
    # yet a catalog deleted with both goes in one statement.
    volume_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("volumes.id", ondelete="NO ACTION"), index=True
    )
    # The folder in the volume, as volumes/paths.py's check_folder gives it: "" for the
    # volume itself, else ending in "/". Each item of the source is a folder below it.
    folder: Mapped[str] = mapped_column(Text, default="", server_default="")

    connection: Mapped[Connection] = relationship(
        lazy="joined",
        foreign_keys=[connection_id],
        primaryjoin="Ingestion.connection_id == Connection.id",
    )
    volume: Mapped[Volume | None] = relationship(lazy="joined")

    @property
    def table_names(self) -> list[str]:
        """The tables it writes, one per item of its source. Runs may pick some."""
        return connector(self.connection.kind).source.model_validate(self.source).table_names
