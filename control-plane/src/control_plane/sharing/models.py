import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.ids import short_id_column


class Share(Base):
    """What a project gives its consumers: a set of objects (query endpoints) and who may
    read them, over the protocols it enables.

    Consumers need not be members of the project: a share is all they see of it.
    """

    __tablename__ = "shares"
    __table_args__ = (
        Index("uq_shares_project_id_name", "project_id", text("lower(display_name)"), unique=True),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    # Keys of protocols.registry.PROTOCOLS: how consumers may read the share.
    protocols: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ShareConsumer(Base):
    """A user, a person or a service account, who may read a share."""

    __tablename__ = "share_consumers"

    share_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("shares.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class QueryEndpoint(Base):
    """An object of a share: a query of the project, fixed by its owners, that the share's
    readers call with values for its parameters, and get the rows of."""

    __tablename__ = "query_endpoints"
    __table_args__ = (
        CheckConstraint("max_rows BETWEEN 1 AND 10000", name="max_rows_range"),
        Index(
            "uq_query_endpoints_share_id_name",
            "share_id",
            text("lower(display_name)"),
            unique=True,
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    share_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("shares.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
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
