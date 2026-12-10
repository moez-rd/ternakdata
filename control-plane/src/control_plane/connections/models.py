import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class ConnectionKind(StrEnum):
    POSTGRES = "postgres"
    REST_API = "rest_api"


class Connection(Base):
    """How to reach a source of data: a PostgreSQL database or a REST API. Belongs to a project."""

    __tablename__ = "connections"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        UniqueConstraint("project_id", "slug"),
        UniqueConstraint("project_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: a connection holds nothing outside this row.
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[ConnectionKind] = mapped_column(
        Enum(
            ConnectionKind,
            name="kind",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda kinds: [k.value for k in kinds],
        )
    )
    # What is not secret, as the kind's schema says (PostgresSettings, RestApiSettings).
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # What is, sealed with SecretBox and bound to this row's id: {"password"} for postgres,
    # {"secret"} (token, API key, password or client secret; "" without auth) for rest_api.
    sealed_secrets: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
