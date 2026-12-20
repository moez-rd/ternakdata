import uuid
from typing import Any

from sqlalchemy import ForeignKeyConstraint, LargeBinary, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.code_sources.registry import code_settings
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.targets.models import Target, TargetKind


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

    def workspace_code(self) -> WorkspaceSettings | None:
        code = code_settings(self.code)
        return code if isinstance(code, WorkspaceSettings) else None
