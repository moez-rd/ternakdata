import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.users.models import User


class Workspace(Base):
    """A tree of code files in a project: each member's private one, or the project's shared one.

    A private workspace belongs to its membership: it goes when its member leaves the
    project, with every file in it.
    """

    __tablename__ = "workspaces"
    __table_args__ = (
        UniqueConstraint("project_id", "user_id", postgresql_nulls_not_distinct=True),
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["project_members.project_id", "project_members.user_id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    # The member whose private workspace it is; None for the project's shared one.
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WorkspaceBlob(Base):
    """A file's content, once for every file and version that holds it.

    Keyed by Git's blob hash, so a later Git sync is a translation. A blob nothing uses
    is deleted by blobs.delete_unused_blobs.
    """

    __tablename__ = "workspace_blobs"

    # Hex. SHA-1 now, as Git servers use; room for SHA-256.
    hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    content: Mapped[bytes] = mapped_column(LargeBinary)
    size: Mapped[int] = mapped_column(BigInteger)
    # Set whenever a file takes the blob, so the cleanup spares one a save is about to use.
    used_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WorkspaceFile(Base):
    """A file at a path in a workspace. Folders are not stored: they are the paths' parts."""

    __tablename__ = "workspace_files"
    __mapper_args__ = {"eager_defaults": True}

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    # Relative to the workspace, as control_plane.paths checked it.
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    hash: Mapped[str] = mapped_column(ForeignKey("workspace_blobs.hash"), index=True)
    size: Mapped[int] = mapped_column(BigInteger)
    # 1 when created, one more with each save. A save names the revision it edits.
    revision: Mapped[int] = mapped_column(Integer)
    # Null while authentication is off, and once the user is removed.
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    editor: Mapped[User | None] = relationship(lazy="joined")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
