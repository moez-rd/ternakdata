import posixpath
from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import WorkspaceServiceDep
from control_plane.workspaces.file_types import FILE_TYPES
from control_plane.workspaces.models import WorkspaceFile
from control_plane.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceEditor,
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

router = APIRouter(prefix="/projects/{project_id}/workspaces", tags=["workspaces"])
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
async def list_workspaces(project_id: str, service: WorkspaceServiceDep) -> list[WorkspaceRead]:
    """The caller's private workspaces, then the project's shared ones. The ones the system
    made come first, then by name."""
    return list(await service.list(project_id))


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_workspace(
    project_id: str, data: WorkspaceCreate, service: WorkspaceServiceDep
) -> WorkspaceRead:
    """Adds a workspace, private to the caller or shared."""
    return await service.create(project_id, data)


@router.get(WORKSPACE)
async def get_workspace(
    project_id: str, workspace_id: str, service: WorkspaceServiceDep
) -> WorkspaceRead:
    return await service.get(project_id, workspace_id)


@router.patch(WORKSPACE)
async def rename_workspace(
    project_id: str, workspace_id: str, data: WorkspaceUpdate, service: WorkspaceServiceDep
) -> WorkspaceRead:
    """Renames an added workspace: a private one its member, a shared one who added it or an
    owner of the project."""
    return await service.rename(project_id, workspace_id, data)


@router.delete(WORKSPACE, status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(
    project_id: str, workspace_id: str, service: WorkspaceServiceDep
) -> None:
    """Deletes an added workspace with every file in it, as who may rename it. Refused while
    a transformation, an ingestion or a job takes its code from it. Published versions stay."""
    await service.delete(project_id, workspace_id)


@router.get(WORKSPACE + "/folders")
async def list_folder(
    project_id: str, workspace_id: str, service: WorkspaceServiceDep, path: FolderPath = ""
) -> WorkspaceFolderListing:
    """One level of the folder: the folders and files directly in it."""
    return WorkspaceFolderListing(entries=await service.list_folder(project_id, workspace_id, path))


@router.post(WORKSPACE + "/folders/move")
async def move_folder(
    project_id: str, workspace_id: str, data: WorkspaceMove, service: WorkspaceServiceDep
) -> WorkspaceFolderChange:
    """Moves or renames a folder with everything in it, at once."""
    return WorkspaceFolderChange(files=await service.move_folder(project_id, workspace_id, data))


@router.delete(WORKSPACE + "/folders")
async def delete_folder(
    project_id: str, workspace_id: str, path: FolderPath, service: WorkspaceServiceDep
) -> WorkspaceFolderChange:
    """Deletes every file under the folder, in its subfolders too."""
    return WorkspaceFolderChange(files=await service.delete_folder(project_id, workspace_id, path))


@router.get(WORKSPACE + "/files")
async def read_file(
    project_id: str, workspace_id: str, path: FilePath, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    return _file(*await service.read(project_id, workspace_id, path))


@router.post(WORKSPACE + "/files", status_code=status.HTTP_201_CREATED)
async def create_file(
    project_id: str, workspace_id: str, data: WorkspaceFileCreate, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    """Creates a file, with its folders. Its extension must be a known file type."""
    return _file(*await service.create_file(project_id, workspace_id, data))


@router.put(WORKSPACE + "/files")
async def save_file(
    project_id: str,
    workspace_id: str,
    path: FilePath,
    data: WorkspaceFileSave,
    service: WorkspaceServiceDep,
) -> WorkspaceFileRead:
    """Saves new content over the revision it edits. If the file has changed since, the
    save is refused with 409, and nothing is overwritten."""
    return _file(*await service.save(project_id, workspace_id, path, data))


@router.post(WORKSPACE + "/files/move")
async def move_file(
    project_id: str, workspace_id: str, data: WorkspaceMove, service: WorkspaceServiceDep
) -> WorkspaceFileRead:
    """Moves or renames a file."""
    return _file(*await service.move_file(project_id, workspace_id, data))


@router.delete(WORKSPACE + "/files", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    project_id: str,
    workspace_id: str,
    path: FilePath,
    service: WorkspaceServiceDep,
    revision: Annotated[
        int | None, Query(description="If given, only this revision is deleted; else 409")
    ] = None,
) -> None:
    await service.delete_file(project_id, workspace_id, path, revision)


def _file(file: WorkspaceFile, content: bytes) -> WorkspaceFileRead:
    return WorkspaceFileRead(
        path=file.path,
        file_type=posixpath.splitext(file.path)[1],
        revision=file.revision,
        hash=file.hash,
        size=file.size,
        content=content.decode(),
        updated_by=WorkspaceEditor.model_validate(file.editor) if file.editor is not None else None,
        updated_at=file.updated_at,
    )
