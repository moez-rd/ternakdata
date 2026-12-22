from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from control_plane.ids import ShortId
from control_plane.projects.schemas import DisplayName
from control_plane.workspaces.file_types import Editor

FilePath = Annotated[str, Field(description="The file's path in the workspace, such as a/b.sql")]
FolderPath = Annotated[str, Field(description="The folder's path in the workspace, such as a/b")]


class WorkspaceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    private: bool = Field(
        description="Only for the caller, or shared: every member reads and writes it"
    )


class WorkspaceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName


class WorkspaceRead(BaseModel):
    id: ShortId
    display_name: str
    private: bool = Field(description="The caller's own, which nobody else sees")
    builtin: bool = Field(description="Made by the system: it cannot be renamed or deleted")
    can_manage: bool = Field(description="Whether the caller may rename and delete it")
    file_count: int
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


class WorkspaceEditor(BaseModel):
    """Who last edited a workspace file: a person, or a service account by its name."""

    model_config = ConfigDict(from_attributes=True)

    display_name: str | None = Field(description="A person's name, from their IdP")
    email: str | None = Field(description="A person's email; unset for a service account")
    name: str | None = Field(description="A service account's name; unset for a person")


class WorkspaceFileRead(BaseModel):
    path: str
    file_type: str = Field(description="Its extension, a key of the file types")
    revision: int = Field(description="Name it when saving this content")
    hash: str = Field(description="Git's blob hash of the content")
    size: int
    content: str
    updated_by: WorkspaceEditor | None = Field(
        description="Who last saved it; null without authentication or once removed"
    )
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
