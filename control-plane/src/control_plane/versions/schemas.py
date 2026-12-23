"""What the API says of published versions, of transformations, Python ingestions and jobs."""

from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from control_plane.environments.models import EnvironmentStatus
from control_plane.ids import ShortId
from control_plane.versions.models import TargetVersion, TargetVersionFile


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


class VersionBase(BaseModel):
    """Code published from a workspace folder: what runs run."""

    model_config = ConfigDict(from_attributes=True, validate_by_name=True)

    number: int = Field(description="1 for the first, one more for each next")
    workspace_id: ShortId | None = Field(
        description="The shared workspace it was published from; null once deleted"
    )
    workspace_name: str = Field(description="That workspace's name when it was published")
    folder: str = Field(description="The folder of the workspace it was published from")
    main: str = Field(description="Its main file, relative to the folder")
    file_count: int
    size: int = Field(description="Its files' sizes added up, in bytes")
    published_by: Publisher | None = Field(
        validation_alias="publisher",
        description="Null without authentication, and once the user is removed",
    )
    published_at: datetime


class VersionRead(VersionBase):
    environment: EnvironmentRead | None = Field(
        description="Its packages; null when its folder has no requirements.txt naming one"
    )


class VersionFileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    path: str = Field(description="Relative to the version's folder")
    hash: str = Field(description="Git's blob hash of the content")
    size: int


class VersionDetail(VersionBase):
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
        description="The code's workspace, folder or main file is not the latest version's"
    )
    environment_failed: bool = Field(
        description="The latest version's environment failed to build: publishing again builds "
        "it again, even with nothing changed"
    )


def version_detail(version: TargetVersion, files: Sequence[TargetVersionFile]) -> VersionDetail:
    """A version with its files and its environment in full."""
    environment = version.environment
    return VersionDetail(
        **dict(VersionBase.model_validate(version)),
        environment=environment and EnvironmentDetail.model_validate(environment),
        files=[VersionFileRead.model_validate(file) for file in files],
    )
