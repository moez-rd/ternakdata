import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.ids import short_id_column


class Connection(Base):
    """How to reach an external system, as its connector says. Belongs to a project."""

    __tablename__ = "connections"
    __table_args__ = (
        Index(
            "uq_connections_project_id_name",
            "project_id",
            text("lower(display_name)"),
            unique=True,
        ),
        UniqueConstraint("project_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: a connection holds nothing outside this row.
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    # The connector, a key of ternakdata_connectors.registry.CONNECTORS. The API takes only
    # those, so the database does not list them: a new connector needs no migration.
    kind: Mapped[str] = mapped_column(String(40))
    # What is not secret, as the connector's Settings say.
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # What is, sealed with SecretBox and bound to this row's id: {"secret"}, as the
    # connector takes it (a password; a token, API key or client secret; "" without one).
    sealed_secrets: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
