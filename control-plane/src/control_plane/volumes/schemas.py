from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.volumes.models import NAME_PATTERN, NAMESPACE_PATTERN

VolumeName = Annotated[str, StringConstraints(pattern=NAME_PATTERN)]
NamespaceName = Annotated[str, StringConstraints(pattern=NAMESPACE_PATTERN)]


class VolumeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: NamespaceName = Field(description="Created if it does not exist")
    name: VolumeName


class VolumeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: VolumeName = Field(description="The new name. No file moves")


class VolumeRead(BaseModel):
    id: UUID
    catalog: str
    namespace: str
    name: str
    path: str = Field(description="Its logical path: volume://<catalog>/<namespace>/<volume>/")
    created_at: datetime
    updated_at: datetime


class EntryRead(BaseModel):
    name: str = Field(description="The last part of the path; a folder's ends with '/'")
    path: str = Field(description="Its logical path, volume://…; a folder's ends with '/'")
    folder: bool
    size: int | None = Field(description="Bytes; files only")
    modified_at: datetime | None = Field(description="Files only")
    etag: str | None = Field(description="Changes when the file's content does; files only")


class FolderListing(BaseModel):
    entries: list[EntryRead] = Field(description="Folders and files directly in it, by path")
    cursor: str | None = Field(description="Pass it as `cursor` for the next page; null at the end")


class FolderDeleted(BaseModel):
    deleted_files: int
