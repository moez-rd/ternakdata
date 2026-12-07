import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    LargeBinary,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.db import Base
from control_plane.projects.models import SLUG_PATTERN


class Transformation(Base):
    """A dbt project in a Git repository, and where its models are written.

    A run checks out `ref` of the repository and runs `dbt build` on Spark, with every
    active catalog of the project. Models land in `catalog`, in `namespace` unless they
    name a schema of their own.
    """

    __tablename__ = "transformations"
    __table_args__ = (
        CheckConstraint(f"slug ~ '{SLUG_PATTERN}'", name="slug_format"),
        UniqueConstraint("project_id", "slug"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    slug: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    repository_url: Mapped[str] = mapped_column(String(500))
    # A branch or a tag.
    ref: Mapped[str] = mapped_column(String(255))
    # The folder of the repository that holds dbt_project.yml; empty for its root.
    subdirectory: Mapped[str] = mapped_column(String(255))
    # For a private repository: an access token, sealed with SecretBox, bound to this
    # row's id, and the user name to send with it (most Git servers take any).
    git_username: Mapped[str | None] = mapped_column(String(100))
    sealed_git_token: Mapped[bytes | None] = mapped_column(LargeBinary)
    # CASCADE: a catalog can only be deleted once it is empty, and then nothing is left
    # for its transformations to keep.
    catalog_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalogs.id", ondelete="CASCADE"), index=True
    )
    namespace: Mapped[str] = mapped_column(String(63))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    catalog: Mapped[Catalog] = relationship(lazy="joined")

    @property
    def runner_name(self) -> str:
        """The name the dbt runner logs this transformation under."""
        return f"transformation_{self.id.hex}"
