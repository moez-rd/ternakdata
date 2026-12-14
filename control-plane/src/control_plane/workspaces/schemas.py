from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.workspaces.file_types import Editor
from control_plane.workspaces.models import NAME_PATTERN

WorkspaceName = Annotated[str, StringConstraints(pattern=NAME_PATTERN)]
FilePath = Annotated[str, Field(description="The file's path in the workspace, such as a/b.sql")]
FolderPath = Annotated[str, Field(description="The folder's path in the workspace, such as a/b")]


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WorkspaceName


class WorkspaceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: WorkspaceName = Field(description="The new name. No file moves")


class WorkspaceRead(BaseModel):
    id: UUID
    name: str | None = Field(description="A shared workspace's; null for the caller's private one")
    private: bool
    created_at: datetime
    updated_at: datetime


class WorkspaceEntryRead(BaseModel):
    name: str = Field(description="The last part of the path; a folder's ends with '/'")
    path: str = Field(description="Relative to the workspace; a folder's ends with '/'")
    folder: bool
    file_type: str | None = Field(description="Its extension, a key of the file types; files only")
    size: int | None = Field(description="Bytes; files only")
    revision: int | None = Field(description="Files only")
    updated_at: datetime | None = Field(description="Files only")


class WorkspaceFolderListing(BaseModel):
    entries: list[WorkspaceEntryRead] = Field(
        description="Folders, then files, directly in it, by name"
    )


class WorkspaceFileRead(BaseModel):
    path: str
    file_type: str = Field(description="Its extension, a key of the file types")
    revision: int = Field(description="Name it when saving this content")
    hash: str = Field(description="Git's blob hash of the content")
    size: int
    content: str
    updated_at: datetime


class WorkspaceFileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: FilePath
    content: str = ""


class WorkspaceFileSave(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    revision: int = Field(description="The revision this content edits, as read")


class WorkspaceMove(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(description="What moves: a file, or a folder")
    to: str = Field(description="Its new path. Nothing may be there yet")


class WorkspaceFolderChange(BaseModel):
    files: int = Field(description="How many files it held")


class WorkspaceFileTypeRead(BaseModel):
    extension: str
    media_type: str
    editor: Editor = Field(description="Which editor the console opens it in")
    language: str | None
