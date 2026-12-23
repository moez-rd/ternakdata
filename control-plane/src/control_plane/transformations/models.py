import uuid
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKeyConstraint, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.catalogs.models import Catalog
from control_plane.targets.models import CodeTarget, TargetKind


class Transformation(CodeTarget):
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

    if TYPE_CHECKING:
        # Every one has both, which the database makes sure of: only a script may have neither.
        catalog: Mapped[Catalog]  # ty: ignore[incompatible-mutable-override]
        namespace: Mapped[str]  # ty: ignore[incompatible-mutable-override]
