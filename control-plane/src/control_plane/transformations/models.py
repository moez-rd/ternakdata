import uuid

from sqlalchemy import ForeignKeyConstraint, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.targets.models import Target, TargetKind


class Transformation(Target):
    """A dbt project in a Git repository, and where its models are written.

    A run checks out `ref` of the repository and runs `dbt build` on Spark, with every
    active catalog of the project. Models land in `catalog`, in `namespace` unless they
    name a schema of their own.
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
    repository_url: Mapped[str] = mapped_column(String(500))
    # A branch or a tag.
    ref: Mapped[str] = mapped_column(String(255))
    # The folder of the repository that holds dbt_project.yml; empty for its root.
    subdirectory: Mapped[str] = mapped_column(String(255))
    # For a private repository: an access token, sealed with SecretBox, bound to this
    # row's id, and the user name to send with it (most Git servers take any).
    git_username: Mapped[str | None] = mapped_column(String(100))
    sealed_git_token: Mapped[bytes | None] = mapped_column(LargeBinary)
