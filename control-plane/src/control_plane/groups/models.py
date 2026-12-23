import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base
from control_plane.ids import short_id_column


class Group(Base):
    """People and service accounts of one project that are given access together. All people,
    the built-in group, has no row (grants/models.py)."""

    __tablename__ = "groups"
    __table_args__ = (
        # So that foreign keys can say: of this project.
        UniqueConstraint("project_id", "id"),
        Index(
            "uq_groups_project_id_name",
            "project_id",
            text("lower(display_name)"),
            unique=True,
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    short_id: Mapped[str] = short_id_column()
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    display_name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupMember(Base):
    """A person or service account in a group. Never a group: a member is a user."""

    __tablename__ = "group_members"
    __table_args__ = (
        # Both CASCADE: it goes with the group, and when the member leaves the project.
        ForeignKeyConstraint(
            ["project_id", "group_id"],
            ["groups.project_id", "groups.id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["project_members.project_id", "project_members.user_id"],
            ondelete="CASCADE",
        ),
    )

    group_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(primary_key=True, index=True)
    project_id: Mapped[uuid.UUID]
