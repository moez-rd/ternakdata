from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr

from control_plane.ingestions.schemas import Identifier, Reference
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.transformations.models import Transformation


def _plain_path(value: str) -> str:
    parts = value.strip("/").split("/") if value.strip("/") else []
    if any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError("must be a plain relative path, without . or .. parts")
    return "/".join(parts)


# The same rules as the dbt runner's: a transformation that saves runs.
RepositoryUrl = Annotated[
    str,
    Field(
        pattern=r"^(https?|file)://\S+$",
        max_length=500,
        description="https:// (or http://) URL to clone the repository from. file:// URLs "
        "work only where the control plane allows local repositories",
    ),
]
GitRef = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$",
        max_length=255,
        description="A branch or a tag",
    ),
]
Subdirectory = Annotated[
    str,
    Field(max_length=255, description="The folder that holds dbt_project.yml; empty: the root"),
    AfterValidator(_plain_path),
]
GitUsername = Annotated[str, Field(max_length=100)]
GitToken = Annotated[SecretStr, Field(max_length=1000)]


class TransformationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    repository_url: RepositoryUrl
    ref: GitRef = "main"
    subdirectory: Subdirectory = ""
    git_username: GitUsername | None = Field(
        default=None, description="For a private repository; most Git servers take any"
    )
    git_token: GitToken | None = Field(
        default=None, description="An access token, for a private repository. Never shown again"
    )
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(
        description="Where models without a schema of their own are written"
    )


class TransformationUpdate(BaseModel):
    """Only what is given changes. A new repository_url without a git_token removes the
    saved token: it was meant for the old repository's server."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    repository_url: RepositoryUrl | None = None
    ref: GitRef | None = None
    subdirectory: Subdirectory | None = None
    git_username: GitUsername | None = Field(default=None, description="Empty to remove it")
    git_token: GitToken | None = Field(default=None, description="Empty to remove it")
    catalog: Reference | None = None
    namespace: Identifier | None = None


class TransformationRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    repository_url: str
    ref: str
    subdirectory: str
    git_username: str | None
    has_git_token: bool = Field(description="Whether an access token is saved; it is never shown")
    catalog: str
    namespace: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, transformation: Transformation) -> Self:
        return cls(
            id=transformation.id,
            slug=transformation.slug,
            display_name=transformation.display_name,
            repository_url=transformation.repository_url,
            ref=transformation.ref,
            subdirectory=transformation.subdirectory,
            git_username=transformation.git_username,
            has_git_token=transformation.sealed_git_token is not None,
            catalog=transformation.catalog.slug,
            namespace=transformation.namespace,
            created_at=transformation.created_at,
            updated_at=transformation.updated_at,
        )
