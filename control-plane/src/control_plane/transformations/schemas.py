from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

from control_plane.environments.models import EnvironmentStatus
from control_plane.ingestions.schemas import Identifier, Reference
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.transformations.code_sources.registry import Code, code_settings
from control_plane.transformations.kinds.registry import variants
from control_plane.transformations.models import Transformation

CodeSecret = Annotated[SecretStr, Field(max_length=1000)]


class TransformationCreateBase(BaseModel):
    """What every kind of transformation is created with. TransformationCreate is one of
    each kind."""

    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    kind: str
    settings: BaseModel
    code: Code = Field(description="Where the code is")
    code_secret: CodeSecret | None = Field(
        default=None,
        description="The code source's secret, such as a Git access token. Never shown again",
    )
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(
        description="Where tables are written when the code names no namespace of its own"
    )


class TransformationReadBase(BaseModel):
    id: UUID
    slug: str
    display_name: str
    kind: str
    settings: BaseModel
    code: Code
    code_location: str = Field(description="Where the code is, as people write it")
    has_code_secret: bool = Field(description="Whether a secret is saved; it is never shown")
    catalog: str
    namespace: str
    published_version: int | None = Field(
        description="The latest version, which runs run: code from a workspace only. Null "
        "until an owner publishes one"
    )
    created_at: datetime
    updated_at: datetime


if TYPE_CHECKING:
    TransformationCreate = TransformationCreateBase
    TransformationRead = TransformationReadBase
else:
    # DbtTransformationCreate, ...: one per kind.
    TransformationCreate = variants(
        TransformationCreateBase,
        "TransformationCreate",
        lambda kind: {"settings": (kind.settings, Field(default_factory=kind.settings))},
    )
    TransformationRead = variants(
        TransformationReadBase,
        "TransformationRead",
        lambda kind: {"settings": (kind.settings, ...)},
    )

_read: TypeAdapter[TransformationReadBase] = TypeAdapter(TransformationRead)


def transformation_read(transformation: Transformation) -> TransformationReadBase:
    return _read.validate_python(
        {
            "id": transformation.id,
            "slug": transformation.slug,
            "display_name": transformation.display_name,
            "kind": transformation.transformation_kind,
            "settings": transformation.settings,
            "code": transformation.code,
            "code_location": code_settings(transformation.code).location(),
            "has_code_secret": transformation.sealed_code_secret is not None,
            "catalog": transformation.catalog.slug,
            "namespace": transformation.namespace,
            "published_version": transformation.published_version
            if code_settings(transformation.code).published
            else None,
            "created_at": transformation.created_at,
            "updated_at": transformation.updated_at,
        }
    )


class TransformationUpdate(BaseModel):
    """Only what is given changes. New code settings that may not keep the saved secret
    (another Git server) remove it, unless code_secret gives a new one."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    # Checked against the transformation's own kind, in the service.
    settings: dict[str, Any] | None = Field(
        default=None, description="Of the transformation's kind"
    )
    code: Code | None = None
    code_secret: CodeSecret | None = Field(default=None, description="Empty to remove it")
    catalog: Reference | None = None
    namespace: Identifier | None = None


class Publisher(BaseModel):
    """Who published a version: a person, or a service account by its name."""

    model_config = ConfigDict(from_attributes=True)

    display_name: str | None = Field(description="A person's name, from their IdP")
    email: str | None = Field(description="A person's email; unset for a service account")
    name: str | None = Field(description="A service account's name; unset for a person")


class EnvironmentRead(BaseModel):
    """The packages of a version's requirements.txt, installed for its runs. Versions with
    the same lockfile share one."""

    model_config = ConfigDict(from_attributes=True)

    hash: str = Field(description="SHA-256 of its lockfile")
    status: EnvironmentStatus = Field(
        description="Runs may use it once it is ready; queued and building until then. "
        "When it failed, its log says why, and publishing again builds it again"
    )
    error: str | None = Field(description="Why the build failed")
    started_at: datetime | None = Field(description="When its build started")
    finished_at: datetime | None = Field(description="When its build ended")


class EnvironmentDetail(EnvironmentRead):
    lockfile: str = Field(
        description="What requirements.txt resolved to: every package pinned, with the hashes "
        "of its wheels"
    )
    log: str = Field(description="What the build wrote")


class TransformationVersionBase(BaseModel):
    """Code an owner published from a workspace folder: what runs run."""

    model_config = ConfigDict(from_attributes=True, validate_by_name=True)

    number: int = Field(description="1 for the first, one more for each next")
    folder: str = Field(description="The folder of the shared workspace it was published from")
    main: str = Field(description="Its main file, relative to the folder")
    file_count: int
    size: int = Field(description="Its files' sizes added up, in bytes")
    published_by: Publisher | None = Field(
        validation_alias="publisher",
        description="Null without authentication, and once the user is removed",
    )
    published_at: datetime


class TransformationVersionRead(TransformationVersionBase):
    environment: EnvironmentRead | None = Field(
        description="Its packages; null when its folder has no requirements.txt naming one"
    )


class VersionFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str = Field(description="Relative to the version's folder")
    hash: str = Field(description="Git's blob hash of the content")
    size: int


class TransformationVersionDetail(TransformationVersionBase):
    environment: EnvironmentDetail | None = Field(
        description="Its packages, with the lockfile and the build's log; null when its folder "
        "has no requirements.txt naming one"
    )
    files: list[VersionFileRead] = Field(description="By path")


class VersionChangesRead(BaseModel):
    """What publishing now would change. Paths are relative to the code's folder."""

    model_config = ConfigDict(from_attributes=True)

    version: int | None = Field(description="The latest version; null before the first")
    added: list[str]
    changed: list[str]
    removed: list[str]
    location_changed: bool = Field(
        description="The code's folder or main file is not the latest version's"
    )
    environment_failed: bool = Field(
        description="The latest version's environment failed to build: publishing again builds "
        "it again, even with nothing changed"
    )
