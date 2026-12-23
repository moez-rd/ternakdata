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
    may_write: bool = Field(
        description="Whether the caller may upload, change and delete its files"
    )
    may_manage: bool = Field(
        description="Whether the caller may rename and delete it: they may write its namespace"
    )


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


class UploadCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="The file's path in the volume, such as a/b.csv")
    size: int = Field(ge=0, description="The file's size in bytes")


class UploadRead(BaseModel):
    id: UUID
    path: str = Field(description="The file's logical path, volume://…")
    size: int
    part_size: int = Field(description="Bytes in each part; the last part holds the rest")
    parts: int = Field(description="How many parts to send, numbered from 1")
    received: list[int] = Field(description="The numbers of the parts received")
    expires_at: datetime = Field(description="When the upload is aborted if not completed")
