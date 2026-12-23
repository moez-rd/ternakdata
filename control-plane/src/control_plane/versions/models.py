import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.environments.models import Environment
from control_plane.users.models import User


class TargetVersion(Base):
    """A target's code as published from a workspace folder: what its runs run,
    never the live files. Kept once published, numbered 1, 2, … per target: a transformation
    whose code is in a workspace, a Python ingestion, or a script."""

    __tablename__ = "target_versions"
    __mapper_args__ = {"eager_defaults": True}

    target_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("targets.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The workspace it was published from: null once deleted. Its name is as it was then.
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL"), index=True
    )
    workspace_name: Mapped[str] = mapped_column(String(100))
    # The folder of the workspace, and its main file, relative to that folder.
    folder: Mapped[str] = mapped_column(Text)
    main: Mapped[str] = mapped_column(Text)
    # How many files it holds, and their sizes added up.
    file_count: Mapped[int] = mapped_column(Integer)
    size: Mapped[int] = mapped_column(BigInteger)
    # Null while authentication is off, and once the user is removed.
    published_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    publisher: Mapped[User | None] = relationship(lazy="joined")
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # The packages of its requirements.txt, which its runs get. None without one.
    environment_hash: Mapped[str | None] = mapped_column(
        ForeignKey("environments.hash"), index=True
    )
    environment: Mapped[Environment | None] = relationship(lazy="joined")


class TargetVersionFile(Base):
    """A file of a version: its content is a workspace blob, which it keeps."""

    __tablename__ = "target_version_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["target_id", "number"],
            ["target_versions.target_id", "target_versions.number"],
            ondelete="CASCADE",
            name="fk_target_version_files_version",
        ),
    )

    target_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Relative to the version's folder.
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    hash: Mapped[str] = mapped_column(ForeignKey("workspace_blobs.hash"), index=True)
    size: Mapped[int] = mapped_column(BigInteger)
