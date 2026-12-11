import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class TargetKind(StrEnum):
    INGESTION = "ingestion"
    TRANSFORMATION = "transformation"


class Target(Base):
    """Something the orchestrator can run and a job can schedule: an ingestion or a
    transformation.

    Concrete target tables (`ingestions`, `transformations`) join 1:1 on `(id, project_id)`,
    so runs, jobs and triggers point to a single non-null `target_id` enforced within the
    same project.
    """

    __tablename__ = "targets"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        UniqueConstraint("project_id", "kind", "slug"),
        UniqueConstraint("project_id", "id"),
        # CASCADE: a catalog can only be deleted once it is empty, and then nothing is left
        # for its targets to keep.
        ForeignKeyConstraint(
            ["project_id", "catalog_id"],
            ["catalogs.project_id", "catalogs.id"],
            ondelete="CASCADE",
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
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    catalog_id: Mapped[uuid.UUID] = mapped_column(index=True)
    namespace: Mapped[str] = mapped_column(String(63))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    catalog: Mapped[Catalog] = relationship(
        lazy="joined",
        foreign_keys=[catalog_id],
        primaryjoin="Target.catalog_id == Catalog.id",
    )

    @property
    def label(self) -> str:
        """Human-readable label such as "Ingestion 'shop'"."""
        return f"{self.kind.value.capitalize()} '{self.slug}'"

    @property
    def runner_name(self) -> str:
        """Stable identifier used by runners for state and logs, independent of slug."""
        return f"{self.kind.value}_{self.id.hex}"
