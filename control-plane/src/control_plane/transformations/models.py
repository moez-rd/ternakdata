import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Integer,
    LargeBinary,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.db import Base
from control_plane.environments.models import Environment
from control_plane.targets.models import Target, TargetKind
from control_plane.users.models import User


class TransformationVersion(Base):
    """A transformation's code as an owner published it from a workspace folder: what its
    runs run, never the live files. Kept once published, numbered 1, 2, … per
    transformation."""

    __tablename__ = "transformation_versions"
    __mapper_args__ = {"eager_defaults": True}

    transformation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("transformations.id", ondelete="CASCADE"), primary_key=True
    )
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Where it was published from, in the project's shared workspace, and its main file,
    # relative to that folder.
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


class TransformationVersionFile(Base):
    """A file of a version: its content is a workspace blob, which it keeps."""

    __tablename__ = "transformation_version_files"
    __table_args__ = (
        ForeignKeyConstraint(
            ["transformation_id", "number"],
            ["transformation_versions.transformation_id", "transformation_versions.number"],
            ondelete="CASCADE",
            # The convention's name is longer than PostgreSQL's 63 characters.
            name="fk_transformation_version_files_version",
        ),
    )

    transformation_id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    number: Mapped[int] = mapped_column(Integer, primary_key=True)
    # Relative to the version's folder.
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    hash: Mapped[str] = mapped_column(ForeignKey("workspace_blobs.hash"), index=True)
    size: Mapped[int] = mapped_column(BigInteger)


class Transformation(Target):
    """Builds tables from tables: code of a kind (dbt), from a code source (Git).

    A run gets the code and runs it on Spark, with every active catalog of the project.
    Tables land in `catalog`, in `namespace` unless the code names another.
    """

    __tablename__ = "transformations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "project_id"],
            ["targets.id", "targets.project_id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {
        "polymorphic_identity": TargetKind.TRANSFORMATION,
        "polymorphic_load": "selectin",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column()
    # A key of kinds.registry.KINDS (the API's `kind`; Target.kind is "transformation"), and
    # its settings, as that kind's model takes them.
    transformation_kind: Mapped[str] = mapped_column("kind", String(40))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # Where the code is: a code source's settings, with its `kind` (code_sources.registry).
    code: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The code source's secret, such as a Git access token: sealed with SecretBox, bound to
    # this row's id.
    sealed_code_secret: Mapped[bytes | None] = mapped_column(LargeBinary)
    # The number of the latest TransformationVersion, which runs run: None until an owner
    # publishes code from a workspace.
    published_version: Mapped[int | None] = mapped_column(Integer)
