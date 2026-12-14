import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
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
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# Of a shared workspace; a private one has no name.
NAME_PATTERN = r"^[a-z0-9][a-z0-9_-]{0,62}$"


class Workspace(Base):
    """A tree of code files in a project: a member's private one, or a shared one.

    A private workspace belongs to its membership: it goes when its member leaves the
    project, with every file in it.
    """

    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint(f"name ~ '{NAME_PATTERN}'", name="name_format"),
        CheckConstraint("(user_id IS NULL) <> (name IS NULL)", name="private_or_shared"),
        UniqueConstraint("project_id", "name"),
        UniqueConstraint("project_id", "user_id"),
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["project_members.project_id", "project_members.user_id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    # The member whose private workspace it is; None for a shared one.
    user_id: Mapped[uuid.UUID | None] = mapped_column()
    # A shared one's; None for a private one.
    name: Mapped[str | None] = mapped_column(String(63))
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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
