import uuid
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.connections.models import Connection
from control_plane.targets.models import Target, TargetKind
from control_plane.volumes.models import Volume
from ternakdata_connectors import volume
from ternakdata_connectors.base import Source
from ternakdata_connectors.registry import connector


class Ingestion(Target):
    """What to copy, how, and where to. It reads a connection's source, or files of a volume
    of the project (no connection), into tables of its namespace; for a connector that reads
    files, it copies them into a folder of a volume in that namespace instead."""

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
        # A connection or a volume to read, never both.
        CheckConstraint("(connection_id IS NULL) <> (source_volume_id IS NULL)", name="one_source"),
    )
    __mapper_args__ = {
        "polymorphic_identity": TargetKind.INGESTION,
        "polymorphic_load": "selectin",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column()
    connection_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    # The volume it reads files of, in any catalog of the project, without a connection. NO
    # ACTION: a volume cannot be deleted while an ingestion reads it.
    source_volume_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("volumes.id", ondelete="NO ACTION"), index=True
    )
    # What to read, without the kind, as the Source of the connection's connector says (a
    # PostgreSQL schema and its tables, a REST API's resources, ...) or a VolumeSource.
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

    connection: Mapped[Connection | None] = relationship(
        lazy="joined",
        foreign_keys=[connection_id],
        primaryjoin="Ingestion.connection_id == Connection.id",
    )
    source_volume: Mapped[Volume | None] = relationship(
        lazy="joined", foreign_keys=[source_volume_id]
    )
    volume: Mapped[Volume | None] = relationship(lazy="joined", foreign_keys=[volume_id])

    @property
    def source_kind(self) -> str:
        """The kind of its source: its connection's, or the volume source's."""
        return self.connection.kind if self.connection is not None else volume.KIND

    @property
    def table_names(self) -> list[str]:
        """The tables it writes, one per item of its source. Runs may pick some."""
        return source_model(self.source_kind).model_validate(self.source).table_names


def source_model(kind: str) -> type[Source]:
    """The Source model of a source kind: a connector's, or the volume source's."""
    return volume.VolumeSource if kind == volume.KIND else connector(kind).source
