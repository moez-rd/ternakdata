import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base


class ProjectRole(StrEnum):
    # Manages the project: its members, its catalogs and who reads them, its settings.
    OWNER = "owner"
    # Works with the data that grants give (grants/models.py).
    MEMBER = "member"


class ProjectMember(Base):
    """A user's role in a project. Without a row here, the project does not exist for them."""

    __tablename__ = "project_members"
    __mapper_args__ = {"eager_defaults": True}

    # CASCADE: deleting a user or a project removes their memberships with them.
    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[ProjectRole] = mapped_column(
        Enum(
            ProjectRole,
            name="role",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda roles: [r.value for r in roles],
        )
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
