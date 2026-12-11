import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class Endpoint(Base):
    """A query endpoint: a query of the project, fixed by its members, that its consumers
    call over HTTP with values for its parameters, and get the rows of as JSON or CSV.

    Consumers need not be members of the project: an endpoint is all they see of it.
    """

    __tablename__ = "endpoints"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        CheckConstraint("max_rows BETWEEN 1 AND 10000", name="max_rows_range"),
        UniqueConstraint("project_id", "slug"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    # One query that reads the project's catalogs, with named parameters (:name).
    sql: Mapped[str] = mapped_column(Text)
    # The parameters, as EndpointParameter says: name, type, default, description.
    parameters: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    # The most rows one call returns.
    max_rows: Mapped[int] = mapped_column(Integer, default=1000)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class EndpointConsumer(Base):
    """A user, a person or a service account, who may call an endpoint."""

    __tablename__ = "endpoint_consumers"

    endpoint_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("endpoints.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
