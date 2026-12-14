import posixpath
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from control_plane.deps import WorkspaceServiceDep
from control_plane.workspaces.file_types import FILE_TYPES
from control_plane.workspaces.models import Workspace, WorkspaceFile
from control_plane.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceFileCreate,
    WorkspaceFileRead,
    WorkspaceFileSave,
    WorkspaceFileTypeRead,
    WorkspaceFolderChange,
    WorkspaceFolderListing,
    WorkspaceMove,
    WorkspaceRead,
    WorkspaceUpdate,
)

router = APIRouter(prefix="/projects/{project_slug}/workspaces", tags=["workspaces"])
file_types_router = APIRouter(tags=["workspaces"])
WORKSPACE = "/{workspace_id}"

# Paths go in the query, relative to the workspace, so they need no escaping in the URL path.
FilePath = Annotated[str, Query(description="The file's path in the workspace, such as a/b.sql")]
FolderPath = Annotated[
    str, Query(description="The folder's path in the workspace, such as a/b; empty for the top")
]


@file_types_router.get("/workspace-file-types")
async def list_file_types() -> list[WorkspaceFileTypeRead]:
    """The file types a workspace may hold. A path with another extension is refused."""
    return [
        WorkspaceFileTypeRead(
            extension=t.extension, media_type=t.media_type, editor=t.editor, language=t.language
        )
        for t in FILE_TYPES.values()
    ]


@router.get("")
async def list_workspaces(project_slug: str, service: WorkspaceServiceDep) -> list[WorkspaceRead]:
    """The caller's private workspace, then the project's shared ones."""
    return [_workspace(workspace) for workspace in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_workspace(
    project_slug: str, data: WorkspaceCreate, service: WorkspaceServiceDep
) -> WorkspaceRead:
    """Creates a shared workspace. Private ones come with membership."""
    return _workspace(await service.create(project_slug, data))


@router.get(WORKSPACE)
async def get_workspace(
    project_slug: str, workspace_id: UUID, service: WorkspaceServiceDep
) -> WorkspaceRead:
    return _workspace(await service.get(project_slug, workspace_id))


@router.patch(WORKSPACE)
async def rename_workspace(
    project_slug: str, workspace_id: UUID, data: WorkspaceUpdate, service: WorkspaceServiceDep
) -> WorkspaceRead:
    return _workspace(await service.rename(project_slug, workspace_id, data))


@router.delete(WORKSPACE, status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(
    project_slug: str,
    workspace_id: UUID,
    confirm_name: Annotated[str, Query(description="Must equal the name, as a safety check")],
    service: WorkspaceServiceDep,
) -> None:
    """Deletes a shared workspace and every file in it."""
    await service.delete(project_slug, workspace_id, confirm_name)


@router.get(WORKSPACE + "/folders")
async def list_folder(
    project_slug: str, workspace_id: UUID, service: WorkspaceServiceDep, path: FolderPath = ""
) -> WorkspaceFolderListing:
    """One level of the folder: the folders and files directly in it."""
    return WorkspaceFolderListing(
        entries=await service.list_folder(project_slug, workspace_id, path)
    )


@router.post(WORKSPACE + "/folders/move")
async def move_folder(
    project_slug: str, workspace_id: UUID, data: WorkspaceMove, service: WorkspaceServiceDep
) -> WorkspaceFolderChange:
    """Moves or renames a folder with everything in it, at once."""
    return WorkspaceFolderChange(files=await service.move_folder(project_slug, workspace_id, data))


@router.delete(WORKSPACE + "/folders")
async def delete_folder(
    project_slug: str, workspace_id: UUID, path: FolderPath, service: WorkspaceServiceDep
) -> WorkspaceFolderChange:
    """Deletes every file under the folder, in its subfolders too."""
    return WorkspaceFolderChange(
        files=await service.delete_folder(project_slug, workspace_id, path)
    )


@router.get(WORKSPACE + "/files")
async def read_file(
    project_slug: str, workspace_id: UUID, path: FilePath, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    return _file(*await service.read(project_slug, workspace_id, path))


@router.post(WORKSPACE + "/files", status_code=status.HTTP_201_CREATED)
async def create_file(
    project_slug: str, workspace_id: UUID, data: WorkspaceFileCreate, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    """Creates a file, with its folders. Its extension must be a known file type."""
    return _file(*await service.create_file(project_slug, workspace_id, data))


@router.put(WORKSPACE + "/files")
async def save_file(
    project_slug: str,
    workspace_id: UUID,
    path: FilePath,
    data: WorkspaceFileSave,
    service: WorkspaceServiceDep,
) -> WorkspaceFileRead:
    """Saves new content over the revision it edits. If the file has changed since, the
    save is refused with 409, and nothing is overwritten."""
    return _file(*await service.save(project_slug, workspace_id, path, data))


@router.post(WORKSPACE + "/files/move")
async def move_file(
    project_slug: str, workspace_id: UUID, data: WorkspaceMove, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    """Moves or renames a file."""
    return _file(*await service.move_file(project_slug, workspace_id, data))


@router.delete(WORKSPACE + "/files", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    project_slug: str,
    workspace_id: UUID,
    path: FilePath,
    service: WorkspaceServiceDep,
    revision: Annotated[
        int | None, Query(description="If given, only this revision is deleted; else 409")
    ] = None,
) -> None:
    await service.delete_file(project_slug, workspace_id, path, revision)


def _workspace(workspace: Workspace) -> WorkspaceRead:
    return WorkspaceRead(
        id=workspace.id,
        name=workspace.name,
        private=workspace.user_id is not None,
        created_at=workspace.created_at,
        updated_at=workspace.updated_at,
    )


def _file(file: WorkspaceFile, content: bytes) -> WorkspaceFileRead:
    return WorkspaceFileRead(
        path=file.path,
        file_type=posixpath.splitext(file.path)[1],
        revision=file.revision,
        hash=file.hash,
        size=file.size,
        content=content.decode(),
        updated_at=file.updated_at,
    )
