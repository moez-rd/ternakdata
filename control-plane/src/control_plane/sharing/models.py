import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.ids import short_id_column
from control_plane.users.models import User


class QueryEndpoint(Base):
    """A query of the project, fixed by its owners, that others call with values for its
    parameters, and get the rows of.

    The project's members may call it. Its collections give it to consumers.
    """

    __tablename__ = "query_endpoints"
    __table_args__ = (
        CheckConstraint("max_rows BETWEEN 1 AND 10000", name="max_rows_range"),
        Index(
            "uq_query_endpoints_project_id_name",
            "project_id",
            text("lower(display_name)"),
            unique=True,
        ),
        UniqueConstraint("project_id", "id"),
        # NO ACTION: a service account cannot be deleted while an endpoint runs as it. Unlike
        # RESTRICT, it is checked last, so a project is still deleted with both.
        ForeignKeyConstraint(["project_id", "run_as_id"], ["users.project_id", "users.id"]),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    # The service account of the project its calls run as, whoever makes them.
    run_as_id: Mapped[uuid.UUID] = mapped_column(index=True)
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

    run_as: Mapped[User] = relationship(
        lazy="joined",
        foreign_keys=[run_as_id],
        primaryjoin="QueryEndpoint.run_as_id == User.id",
    )

    @property
    def label(self) -> str:
        return f"Endpoint '{self.display_name}'"


class Collection(Base):
    """What a project gives its consumers: a set of its query endpoints and who may call
    them, over the protocols it enables.

    Consumers need not be members of the project: their collections are all they see of it.
    """

    __tablename__ = "collections"
    __table_args__ = (
        Index(
            "uq_collections_project_id_name",
            "project_id",
            text("lower(display_name)"),
            unique=True,
        ),
        UniqueConstraint("project_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    # Keys of protocols.registry.PROTOCOLS: how its consumers may call its endpoints.
    protocols: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CollectionEndpoint(Base):
    """A query endpoint in a collection, both of the same project."""

    __tablename__ = "collection_endpoints"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "collection_id"],
            ["collections.project_id", "collections.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["project_id", "endpoint_id"],
            ["query_endpoints.project_id", "query_endpoints.id"],
            ondelete="CASCADE",
        ),
    )

    project_id: Mapped[uuid.UUID]
    collection_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    endpoint_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, index=True)


class CollectionConsumer(Base):
    """A user, a person or a service account, whom a collection is given to."""

    __tablename__ = "collection_consumers"

    collection_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("collections.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
