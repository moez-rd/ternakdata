import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

# Ingestion, Transformation and Script join targets as soon as they are defined, which needs
# the table of every foreign key of targets.
import control_plane.projects.models  # noqa: F401
from control_plane.catalogs.models import Catalog
from control_plane.code_sources.base import CodeSourceSettings
from control_plane.code_sources.registry import CODE, code_settings
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.db import Base
from control_plane.ids import short_id_column
from control_plane.users.models import User
from control_plane.workspaces.models import Workspace


class TargetKind(StrEnum):
    INGESTION = "ingestion"
    TRANSFORMATION = "transformation"
    SCRIPT = "script"


# What a run does, as JSON: the run request of an ingestion or a transformation, or a script's
# parameters, each with its name, type and value.
RunParameters = dict[str, Any] | list[dict[str, Any]]


class Target(Base):
    """Something the orchestrator can run and a job can schedule: an ingestion, a
    transformation or a script.

    Concrete target tables (`ingestions`, `transformations`, `scripts`) join 1:1 on
    `(id, project_id)`, so runs, jobs and triggers point to a single non-null `target_id`
    enforced within the same project.
    """

    __tablename__ = "targets"
    __table_args__ = (
        Index(
            "uq_targets_project_id_kind_name",
            "project_id",
            "kind",
            text("lower(display_name)"),
            unique=True,
        ),
        UniqueConstraint("project_id", "id"),
        # Where it writes. A script's code says that itself: these are only its default, if any.
        CheckConstraint(
            "(catalog_id IS NULL) = (namespace IS NULL)"
            " AND (kind = 'script' OR catalog_id IS NOT NULL)",
            name="catalog_and_namespace",
        ),
        # CASCADE: a catalog can only be deleted once it is empty, and then nothing is left
        # for its targets to keep. A script loses it as its default before (CatalogService).
        ForeignKeyConstraint(
            ["project_id", "catalog_id"],
            ["catalogs.project_id", "catalogs.id"],
            ondelete="CASCADE",
        ),
        # RESTRICT: a service account cannot be deleted while a target runs as it. A project
        # is only deleted once its targets are gone.
        ForeignKeyConstraint(
            ["project_id", "run_as_id"],
            ["users.project_id", "users.id"],
            ondelete="RESTRICT",
        ),
        # NO ACTION: a workspace cannot be deleted while a target takes its code from it,
        # yet a project deleted with both goes in one statement.
        ForeignKeyConstraint(
            ["project_id", "workspace_id"],
            ["workspaces.project_id", "workspaces.id"],
            ondelete="NO ACTION",
        ),
    )
    __mapper_args__ = {
        "polymorphic_on": "kind",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    kind: Mapped[TargetKind] = mapped_column(
        Enum(
            TargetKind,
            name="target_kind",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda kinds: [k.value for k in kinds],
        )
    )
    short_id: Mapped[str] = short_id_column()
    display_name: Mapped[str] = mapped_column(String(100))
    catalog_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    namespace: Mapped[str | None] = mapped_column(String(63))
    # The service account of the project its runs run as, whoever starts them.
    run_as_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # The shared workspace its code is in; None for code that is not published.
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    # The number of its latest TargetVersion, which runs run: None until its code
    # is published from a workspace, and for targets whose code is not published.
    published_version: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    catalog: Mapped[Catalog | None] = relationship(
        lazy="joined",
        foreign_keys=[catalog_id],
        primaryjoin="Target.catalog_id == Catalog.id",
    )
    run_as: Mapped[User] = relationship(
        lazy="joined",
        foreign_keys=[run_as_id],
        primaryjoin="Target.run_as_id == User.id",
    )
    workspace: Mapped[Workspace | None] = relationship(
        lazy="joined",
        foreign_keys=[workspace_id],
        primaryjoin="Target.workspace_id == Workspace.id",
    )

    @property
    def noun(self) -> str:
        """What messages call it, before its name."""
        return self.kind.value

    @property
    def label(self) -> str:
        """Human-readable label such as "Ingestion 'Shop'"."""
        return f"{self.noun.capitalize()} '{self.display_name}'"

    def workspace_code(self) -> WorkspaceSettings | None:
        """Where its code is in its workspace, for code that is published, and that runs run
        published (versions.service). None for any other."""
        return None

    @property
    def runner_name(self) -> str:
        """Stable identifier used by runners for state and logs, independent of its name."""
        return f"{self.kind.value}_{self.id.hex}"


class CodeTarget(Target):
    """A target whose code is in a code source: a transformation or a script. targets.code
    sets both columns."""

    __abstract__ = True

    # Where the code is: a code source's settings, with its `kind` (code_sources.registry),
    # but without the workspace, which Target.workspace_id keeps.
    code: Mapped[dict[str, Any]] = mapped_column(JSONB)
    # The code source's secret, such as a Git access token: sealed with SecretBox, bound to
    # this row's id.
    sealed_code_secret: Mapped[bytes | None] = mapped_column(LargeBinary)

    def code_source(self) -> CodeSourceSettings:
        """Where the code is, as its code source's model."""
        return code_settings(CODE, self.code, self.workspace.id if self.workspace else None)

    @property
    def code_location(self) -> str:
        """Where the code is, as people write it."""
        return self.code_source().location(self.workspace.display_name if self.workspace else None)

    def workspace_code(self) -> WorkspaceSettings | None:
        code = self.code_source()
        return code if isinstance(code, WorkspaceSettings) else None
