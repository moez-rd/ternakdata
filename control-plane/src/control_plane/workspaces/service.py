"""Workspaces and their files, as the caller may see and change them.

Access follows the project role (control_plane.access). A private workspace exists only
for its member, platform admins included. In a shared one every member reads and writes
files; owners create, rename and delete it. Each write locks its workspace, so what it
checked first (free paths, sizes) still holds when it commits.
"""

import posixpath
import uuid
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, delete, false, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane import paths
from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError, TooLargeError
from control_plane.projects.models import Project
from control_plane.workspaces import blobs
from control_plane.workspaces.file_types import FileType, file_type
from control_plane.workspaces.limits import WorkspaceLimits
from control_plane.workspaces.models import Workspace, WorkspaceFile
from control_plane.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceEntryRead,
    WorkspaceFileCreate,
    WorkspaceFileSave,
    WorkspaceMove,
    WorkspaceUpdate,
)

MAX_PATH_BYTES = 1024


class WorkspaceService:
    def __init__(
        self, session: AsyncSession, limits: WorkspaceLimits, principal: Principal
    ) -> None:
        self.session = session
        self.limits = limits
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Workspace]:
        """The caller's private workspace first, then the shared ones by name."""
        project = await find_project(self.session, self.principal, project_slug)
        mine = (
            Workspace.user_id == self.principal.user_id
            if self.principal.user_id is not None
            else false()
        )
        workspaces = await self.session.scalars(
            select(Workspace)
            .where(Workspace.project_id == project.id, or_(Workspace.user_id.is_(None), mine))
            .order_by(Workspace.name.nulls_first())
        )
        return workspaces.all()

    async def get(self, project_slug: str, workspace_id: uuid.UUID) -> Workspace:
        project = await find_project(self.session, self.principal, project_slug)
        return await self._find(project, workspace_id)

    async def create(self, project_slug: str, data: WorkspaceCreate) -> Workspace:
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        workspace = Workspace(id=uuid.uuid7(), project_id=project.id, name=data.name)
        self.session.add(workspace)
        await self._commit_name(data.name)
        return workspace

    async def rename(
        self, project_slug: str, workspace_id: uuid.UUID, data: WorkspaceUpdate
    ) -> Workspace:
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        workspace = _shared(await self._find(project, workspace_id))
        workspace.name = data.name
        await self._commit_name(data.name)
        return workspace

    async def delete(self, project_slug: str, workspace_id: uuid.UUID, confirm_name: str) -> None:
        """Deletes the shared workspace and every file in it."""
        project = await find_project(self.session, self.principal, project_slug, owner=True)
        workspace = _shared(await self._find(project, workspace_id))
        if confirm_name != workspace.name:
            raise InvalidRequestError("confirm_name must match the workspace name")
        await self.session.delete(workspace)
        await self.session.commit()

    async def list_folder(
        self, project_slug: str, workspace_id: uuid.UUID, folder: str
    ) -> Sequence[WorkspaceEntryRead]:
        """One level of the folder: its folders, then its files, each by name."""
        prefix = paths.check_folder(folder, MAX_PATH_BYTES)
        workspace = await self.get(project_slug, workspace_id)
        rest = func.substr(WorkspaceFile.path, len(prefix) + 1)
        within = _under(workspace, prefix)
        folders = await self.session.scalars(
            select(func.split_part(rest, "/", 1).label("name"))
            .where(within, func.strpos(rest, "/") > 0)
            .distinct()
            .order_by("name")
        )
        files = await self.session.scalars(
            select(WorkspaceFile)
            .where(within, func.strpos(rest, "/") == 0)
            .order_by(WorkspaceFile.path)
        )
        return [_folder_entry(prefix, name) for name in folders] + [
            _file_entry(file) for file in files
        ]

    async def read(
        self, project_slug: str, workspace_id: uuid.UUID, path: str
    ) -> tuple[WorkspaceFile, bytes]:
        checked = paths.check_file(path, MAX_PATH_BYTES)
        workspace = await self.get(project_slug, workspace_id)
        file = await self._file(workspace, checked)
        return file, await blobs.read(self.session, file.hash)

    async def create_file(
        self, project_slug: str, workspace_id: uuid.UUID, data: WorkspaceFileCreate
    ) -> tuple[WorkspaceFile, bytes]:
        path, kind = _checked_file(data.path)
        content = self._normalized(kind, data.content.encode())
        workspace = await self._writable(project_slug, workspace_id)
        await self._check_free(workspace, path)
        await self._check_size(workspace, len(content))
        file = WorkspaceFile(
            workspace_id=workspace.id,
            path=path,
            hash=await blobs.store(self.session, content),
            size=len(content),
            revision=1,
            updated_by=self.principal.user_id,
        )
        self.session.add(file)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"'{path}' already exists") from None
        return file, content

    async def save(
        self, project_slug: str, workspace_id: uuid.UUID, path: str, data: WorkspaceFileSave
    ) -> tuple[WorkspaceFile, bytes]:
        """Replaces the content, if it is still at the revision the caller edited."""
        checked, kind = _checked_file(path)
        content = self._normalized(kind, data.content.encode())
        workspace = await self._writable(project_slug, workspace_id)
        file = await self._file(workspace, checked)
        _check_revision(file, data.revision)
        digest = blobs.git_hash(content)
        if digest != file.hash:
            await self._check_size(workspace, len(content), replacing=file.size)
            file.hash = await blobs.store(self.session, content)
            file.size = len(content)
            file.revision += 1
            file.updated_by = self.principal.user_id
        await self.session.commit()
        return file, content

    async def move_file(
        self, project_slug: str, workspace_id: uuid.UUID, data: WorkspaceMove
    ) -> tuple[WorkspaceFile, bytes]:
        """Moves or renames a file. A new extension must fit its content."""
        source = paths.check_file(data.path, MAX_PATH_BYTES)
        target, kind = _checked_file(data.to)
        workspace = await self._writable(project_slug, workspace_id)
        file = await self._file(workspace, source)
        content = await blobs.read(self.session, file.hash)
        if target == source:
            return file, content
        await self._check_free(workspace, target)
        if file_type(source) != kind:
            content = self._normalized(kind, content)
            await self._check_size(workspace, len(content), replacing=file.size)
            file.hash = await blobs.store(self.session, content)
            file.size = len(content)
            file.revision += 1
        file.path = target
        file.updated_by = self.principal.user_id
        await self.session.commit()
        return file, content

    async def delete_file(
        self, project_slug: str, workspace_id: uuid.UUID, path: str, revision: int | None
    ) -> None:
        checked = paths.check_file(path, MAX_PATH_BYTES)
        workspace = await self._writable(project_slug, workspace_id)
        file = await self._file(workspace, checked)
        if revision is not None:
            _check_revision(file, revision)
        await self.session.delete(file)
        await self.session.commit()

    async def move_folder(
        self, project_slug: str, workspace_id: uuid.UUID, data: WorkspaceMove
    ) -> int:
        """Moves or renames a folder with everything in it, at once. Returns its file count."""
        source = paths.check_folder(data.path, MAX_PATH_BYTES)
        target = paths.check_folder(data.to, MAX_PATH_BYTES)
        if "" in (source, target):
            raise InvalidRequestError("The workspace itself is not a folder that moves")
        if target.startswith(source):
            raise InvalidRequestError("A folder cannot move into itself")
        workspace = await self._writable(project_slug, workspace_id)
        within = _under(workspace, source)
        files, longest = (
            await self.session.execute(
                select(func.count(), func.max(func.octet_length(WorkspaceFile.path))).where(within)
            )
        ).one()
        if files == 0:
            raise NotFoundError(f"Folder '{source}' not found")
        if longest - len(source.encode()) + len(target.encode()) > MAX_PATH_BYTES:
            raise paths.InvalidPathError(f"A path holds at most {MAX_PATH_BYTES} bytes")
        await self._check_free(workspace, target.removesuffix("/"))
        await self.session.execute(
            update(WorkspaceFile)
            .where(within)
            .values(
                path=target + func.substr(WorkspaceFile.path, len(source) + 1),
                updated_by=self.principal.user_id,
            )
            .execution_options(synchronize_session=False)
        )
        await self.session.commit()
        return files

    async def delete_folder(self, project_slug: str, workspace_id: uuid.UUID, path: str) -> int:
        """Deletes every file under the folder. Returns how many."""
        folder = paths.check_folder(path, MAX_PATH_BYTES)
        if folder == "":
            raise InvalidRequestError("Name a folder; the workspace itself is deleted on its own")
        workspace = await self._writable(project_slug, workspace_id)
        result = cast(
            CursorResult[Any],
            await self.session.execute(
                delete(WorkspaceFile)
                .where(_under(workspace, folder))
                .execution_options(synchronize_session=False)
            ),
        )
        if result.rowcount == 0:
            raise NotFoundError(f"Folder '{folder}' not found")
        await self.session.commit()
        return result.rowcount

    async def _find(
        self, project: Project, workspace_id: uuid.UUID, *, lock: bool = False
    ) -> Workspace:
        query = select(Workspace).where(
            Workspace.id == workspace_id, Workspace.project_id == project.id
        )
        workspace = await self.session.scalar(query.with_for_update() if lock else query)
        # Someone else's private workspace does not exist for the caller.
        if workspace is None or workspace.user_id not in (None, self.principal.user_id):
            raise NotFoundError(f"Workspace '{workspace_id}' not found")
        return workspace

    async def _writable(self, project_slug: str, workspace_id: uuid.UUID) -> Workspace:
        project = await find_project(self.session, self.principal, project_slug)
        return await self._find(project, workspace_id, lock=True)

    async def _file(self, workspace: Workspace, path: str) -> WorkspaceFile:
        file = await self.session.get(WorkspaceFile, (workspace.id, path))
        if file is None:
            raise NotFoundError(f"File '{path}' not found")
        return file

    async def _check_free(self, workspace: Workspace, path: str) -> None:
        """Refuses a path taken by a file or a folder, or below a file."""
        parts = path.split("/")
        ancestors = ["/".join(parts[:end]) for end in range(1, len(parts))]
        clash = await self.session.scalar(
            select(WorkspaceFile.path)
            .where(
                WorkspaceFile.workspace_id == workspace.id,
                or_(
                    WorkspaceFile.path == path,
                    func.starts_with(WorkspaceFile.path, path + "/"),
                    WorkspaceFile.path.in_(ancestors),
                ),
            )
            .limit(1)
        )
        if clash is None:
            return
        if clash == path:
            raise ConflictError(f"'{path}' already exists")
        if clash in ancestors:
            raise ConflictError(f"'{clash}' is a file, so it cannot hold '{path}'")
        raise ConflictError(f"'{path}' is a folder")

    def _normalized(self, kind: FileType, content: bytes) -> bytes:
        # Checked before normalizing too, so nothing large is parsed.
        self._check_file_size(len(content))
        return kind.normalize(content)

    def _check_file_size(self, size: int) -> None:
        if size > self.limits.max_file_size:
            raise TooLargeError(f"A file holds at most {self.limits.max_file_size} bytes")

    async def _check_size(self, workspace: Workspace, size: int, *, replacing: int = 0) -> None:
        self._check_file_size(size)
        total = await self.session.scalar(
            select(func.coalesce(func.sum(WorkspaceFile.size), 0)).where(
                WorkspaceFile.workspace_id == workspace.id
            )
        )
        if (total or 0) - replacing + size > self.limits.max_size:
            raise TooLargeError(
                f"A workspace holds at most {self.limits.max_size} bytes; this one holds {total}"
            )

    async def _commit_name(self, name: str) -> None:
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"A workspace named '{name}' already exists") from None


def private_workspace(project_id: uuid.UUID, user_id: uuid.UUID) -> Workspace:
    """The private workspace a member gets on joining a project."""
    return Workspace(id=uuid.uuid7(), project_id=project_id, user_id=user_id)


def _checked_file(path: str) -> tuple[str, FileType]:
    checked = paths.check_file(path, MAX_PATH_BYTES)
    return checked, file_type(checked)


def _shared(workspace: Workspace) -> Workspace:
    if workspace.user_id is not None:
        raise ConflictError("A private workspace is its member's: it is not renamed or deleted")
    return workspace


def _check_revision(file: WorkspaceFile, revision: int) -> None:
    if revision != file.revision:
        raise ConflictError(
            f"'{file.path}' changed since revision {revision}: it is at revision "
            f"{file.revision}. Read it again before saving"
        )


def _under(workspace: Workspace, prefix: str) -> ColumnElement[bool]:
    return (WorkspaceFile.workspace_id == workspace.id) & func.starts_with(
        WorkspaceFile.path, prefix
    )


def _folder_entry(prefix: str, name: str) -> WorkspaceEntryRead:
    return WorkspaceEntryRead(
        name=name + "/",
        path=f"{prefix}{name}/",
        folder=True,
        file_type=None,
        size=None,
        revision=None,
        updated_at=None,
    )


def _file_entry(file: WorkspaceFile) -> WorkspaceEntryRead:
    return WorkspaceEntryRead(
        name=file.path.rsplit("/", 1)[-1],
        path=file.path,
        folder=False,
        file_type=posixpath.splitext(file.path)[1],
        size=file.size,
        revision=file.revision,
        updated_at=file.updated_at,
    )
