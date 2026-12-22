"""Workspaces and their files, as the caller may see and change them.

Access follows the project role (control_plane.access). A private workspace exists only
for its member: for anyone else, platform admins included, it is not found. In a shared one
every member reads and writes files. Members add workspaces beside the built-in ones; a
private one is its member's to rename and delete, a shared one its creator's and the
project's owners'. Each write locks its workspace, so what it checked first (free paths,
sizes) still holds when it commits.
"""

import posixpath
import uuid
from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import ColumnElement, CursorResult, delete, false, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane import paths
from control_plane.access import find_project, is_owner
from control_plane.auth.principal import Principal
from control_plane.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    NotFoundError,
    TooLargeError,
)
from control_plane.ids import new_id
from control_plane.members.models import ProjectMember
from control_plane.names import Names, commit_named
from control_plane.projects.models import Project
from control_plane.targets.models import Target
from control_plane.workspaces import blobs
from control_plane.workspaces.file_types import FileType, file_type
from control_plane.workspaces.limits import MAX_PATH_BYTES, WorkspaceLimits
from control_plane.workspaces.models import Workspace, WorkspaceFile
from control_plane.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceEntryRead,
    WorkspaceFileCreate,
    WorkspaceFileSave,
    WorkspaceMove,
    WorkspaceRead,
    WorkspaceUpdate,
)


class WorkspaceService:
    def __init__(
        self, session: AsyncSession, limits: WorkspaceLimits, principal: Principal
    ) -> None:
        self.session = session
        self.limits = limits
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[WorkspaceRead]:
        """The caller's private workspaces, then the project's shared ones; of each, the
        built-in one first, then by name."""
        project = await find_project(self.session, self.principal, project_id)
        mine = (
            Workspace.user_id == self.principal.user_id
            if self.principal.user_id is not None
            else false()
        )
        workspaces = await self.session.scalars(
            select(Workspace)
            .where(Workspace.project_id == project.id, or_(Workspace.user_id.is_(None), mine))
            .order_by(
                Workspace.user_id.nulls_last(),
                Workspace.builtin.desc(),
                func.lower(Workspace.display_name),
            )
        )
        return await self._read_all(project, workspaces.all())

    async def get(self, project_id: str, workspace_id: str) -> WorkspaceRead:
        project = await find_project(self.session, self.principal, project_id)
        return await self._read_one(project, await self._find(project, workspace_id))

    async def create(self, project_id: str, data: WorkspaceCreate) -> WorkspaceRead:
        """Adds a workspace, up to the limit per member."""
        project = await find_project(self.session, self.principal, project_id)
        # Locked, so that two requests at once do not both add the last one.
        member = await self.session.scalar(
            select(ProjectMember)
            .where(
                ProjectMember.project_id == project.id,
                ProjectMember.user_id == self.principal.user_id,
            )
            .with_for_update(key_share=True)
        )
        if member is not None:
            await self._check_may_add(member)
        elif data.private:
            raise InvalidRequestError(
                f"Only members of project '{project.display_name}' have private workspaces in it"
            )
        user_id = member.user_id if member is not None else None
        workspace = Workspace(
            id=await new_id(self.session, Workspace),
            project_id=project.id,
            display_name=data.display_name,
            user_id=user_id if data.private else None,
            builtin=False,
            created_by=None if data.private else user_id,
        )
        await _names(workspace).check_free(self.session, data.display_name)
        self.session.add(workspace)
        await commit_named(self.session)
        return await self._read_one(project, workspace)

    async def rename(
        self, project_id: str, workspace_id: str, data: WorkspaceUpdate
    ) -> WorkspaceRead:
        project = await find_project(self.session, self.principal, project_id)
        workspace = await self._managed(project, workspace_id)
        await _names(workspace).check_free(self.session, data.display_name, besides=workspace.id)
        workspace.display_name = data.display_name
        await commit_named(self.session)
        return await self._read_one(project, workspace)

    async def delete(self, project_id: str, workspace_id: str) -> None:
        """Deletes the workspace with its files. Refused while a target takes its code from
        it; published versions keep their files."""
        project = await find_project(self.session, self.principal, project_id)
        workspace = await self._managed(project, workspace_id, delete=True)
        targets = await self.session.scalars(
            select(Target)
            .where(Target.workspace_id == workspace.id)
            .order_by(Target.kind, func.lower(Target.display_name))
        )
        if labels := [target.label for target in targets]:
            raise ConflictError(
                f"Workspace '{workspace.display_name}' holds the code of {', '.join(labels)}: "
                "give them code from elsewhere, or delete them, first"
            )
        await self.session.delete(workspace)
        await self.session.commit()

    async def list_folder(
        self, project_id: str, workspace_id: str, folder: str
    ) -> Sequence[WorkspaceEntryRead]:
        """One level of the folder: its folders, then its files, each by name."""
        prefix = paths.check_folder(folder, MAX_PATH_BYTES)
        workspace = await self._readable(project_id, workspace_id)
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
        self, project_id: str, workspace_id: str, path: str
    ) -> tuple[WorkspaceFile, bytes]:
        checked = paths.check_file(path, MAX_PATH_BYTES)
        workspace = await self._readable(project_id, workspace_id)
        file = await self._file(workspace, checked)
        return file, await blobs.read(self.session, file.hash)

    async def create_file(
        self, project_id: str, workspace_id: str, data: WorkspaceFileCreate
    ) -> tuple[WorkspaceFile, bytes]:
        path, kind = _checked_file(data.path)
        content = self._normalized(kind, data.content.encode())
        workspace = await self._writable(project_id, workspace_id)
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
        await self.session.refresh(file, ["editor"])
        return file, content

    async def save(
        self, project_id: str, workspace_id: str, path: str, data: WorkspaceFileSave
    ) -> tuple[WorkspaceFile, bytes]:
        """Replaces the content, if it is still at the revision the caller edited."""
        checked, kind = _checked_file(path)
        content = self._normalized(kind, data.content.encode())
        workspace = await self._writable(project_id, workspace_id)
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
        await self.session.refresh(file, ["editor"])
        return file, content

    async def move_file(
        self, project_id: str, workspace_id: str, data: WorkspaceMove
    ) -> tuple[WorkspaceFile, bytes]:
        """Moves or renames a file. A new extension must fit its content."""
        source = paths.check_file(data.path, MAX_PATH_BYTES)
        target, kind = _checked_file(data.to)
        workspace = await self._writable(project_id, workspace_id)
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
        await self.session.refresh(file, ["editor"])
        return file, content

    async def delete_file(
        self, project_id: str, workspace_id: str, path: str, revision: int | None
    ) -> None:
        checked = paths.check_file(path, MAX_PATH_BYTES)
        workspace = await self._writable(project_id, workspace_id)
        file = await self._file(workspace, checked)
        if revision is not None:
            _check_revision(file, revision)
        await self.session.delete(file)
        await self.session.commit()

    async def move_folder(self, project_id: str, workspace_id: str, data: WorkspaceMove) -> int:
        """Moves or renames a folder with everything in it, at once. Returns its file count."""
        source = paths.check_folder(data.path, MAX_PATH_BYTES)
        target = paths.check_folder(data.to, MAX_PATH_BYTES)
        if "" in (source, target):
            raise InvalidRequestError("The workspace itself is not a folder that moves")
        if target.startswith(source):
            raise InvalidRequestError("A folder cannot move into itself")
        workspace = await self._writable(project_id, workspace_id)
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

    async def delete_folder(self, project_id: str, workspace_id: str, path: str) -> int:
        """Deletes every file under the folder. Returns how many."""
        folder = paths.check_folder(path, MAX_PATH_BYTES)
        if folder == "":
            raise InvalidRequestError("The workspace itself is not a folder that can be deleted")
        workspace = await self._writable(project_id, workspace_id)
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

    async def _check_may_add(self, member: ProjectMember) -> None:
        added = await self.session.scalar(
            select(func.count())
            .select_from(Workspace)
            .where(
                Workspace.project_id == member.project_id,
                Workspace.builtin.is_(False),
                or_(Workspace.user_id == member.user_id, Workspace.created_by == member.user_id),
            )
        )
        if (added or 0) >= self.limits.max_per_member:
            raise ConflictError(
                f"You have added {added} workspaces to this project, the most a member may: "
                "delete one first"
            )

    async def _read_all(
        self, project: Project, workspaces: Sequence[Workspace]
    ) -> Sequence[WorkspaceRead]:
        owner = await is_owner(self.session, self.principal, project.id)
        rows = await self.session.execute(
            select(WorkspaceFile.workspace_id, func.count())
            .where(WorkspaceFile.workspace_id.in_([workspace.id for workspace in workspaces]))
            .group_by(WorkspaceFile.workspace_id)
        )
        files = {workspace_id: count for workspace_id, count in rows}
        return [
            WorkspaceRead(
                id=workspace.short_id,
                display_name=workspace.display_name,
                private=workspace.user_id is not None,
                builtin=workspace.builtin,
                can_manage=not workspace.builtin and self._manages(workspace, owner=owner),
                file_count=files.get(workspace.id, 0),
                created_at=workspace.created_at,
                updated_at=workspace.updated_at,
            )
            for workspace in workspaces
        ]

    async def _read_one(self, project: Project, workspace: Workspace) -> WorkspaceRead:
        [read] = await self._read_all(project, [workspace])
        return read

    def _manages(self, workspace: Workspace, *, owner: bool) -> bool:
        """Whether the caller, who sees the workspace, may rename and delete it if added."""
        if workspace.user_id is not None:
            return True
        return owner or (
            workspace.created_by is not None and workspace.created_by == self.principal.user_id
        )

    async def _managed(
        self, project: Project, workspace_id: str, *, delete: bool = False
    ) -> Workspace:
        """The added workspace, locked, for the caller to rename or delete."""
        workspace = await self._find(project, workspace_id, lock=True, delete=delete)
        if workspace.builtin:
            raise ConflictError(
                f"Workspace '{workspace.display_name}' is built in: it cannot be renamed or deleted"
            )
        owner = await is_owner(self.session, self.principal, project.id)
        if not self._manages(workspace, owner=owner):
            raise ForbiddenError(
                f"Only who added workspace '{workspace.display_name}' and owners of project "
                f"'{project.display_name}' can do this"
            )
        return workspace

    async def _find(
        self, project: Project, workspace_id: str, *, lock: bool = False, delete: bool = False
    ) -> Workspace:
        query = select(Workspace).where(
            Workspace.short_id == workspace_id, Workspace.project_id == project.id
        )
        if lock:
            # Targets that start or keep taking code from it wait for a deletion only.
            query = query.with_for_update(key_share=not delete)
        workspace = await self.session.scalar(query)
        # Someone else's private workspace does not exist for the caller.
        if workspace is None or workspace.user_id not in (None, self.principal.user_id):
            raise NotFoundError(f"Workspace '{workspace_id}' not found")
        return workspace

    async def _readable(self, project_id: str, workspace_id: str) -> Workspace:
        project = await find_project(self.session, self.principal, project_id)
        return await self._find(project, workspace_id)

    async def _writable(self, project_id: str, workspace_id: str) -> Workspace:
        project = await find_project(self.session, self.principal, project_id)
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


async def find_code_workspace(
    session: AsyncSession, project: Project, workspace_id: str
) -> Workspace:
    """The shared workspace of the project a target is to take its code from. It is not
    deleted before the commit. A private one is refused as one that does not exist."""
    workspace = await session.scalar(
        select(Workspace)
        .where(
            Workspace.project_id == project.id,
            Workspace.short_id == workspace_id,
            Workspace.user_id.is_(None),
        )
        .with_for_update(read=True, key_share=True)
    )
    if workspace is None:
        raise InvalidRequestError(
            f"Project '{project.display_name}' has no shared workspace '{workspace_id}'"
        )
    return workspace


async def folder_files(
    session: AsyncSession, workspace: Workspace, folder: str, *, lock: bool = False
) -> Sequence[WorkspaceFile]:
    """The files under `folder` (as paths.check_folder gives it) of the workspace, by path.
    With `lock`, no write changes the workspace until the commit, so the files are one state
    of the folder."""
    if lock:
        await session.execute(
            select(Workspace.id).where(Workspace.id == workspace.id).with_for_update(key_share=True)
        )
    files = await session.scalars(
        select(WorkspaceFile).where(_under(workspace, folder)).order_by(WorkspaceFile.path)
    )
    return files.all()


async def shared_workspace(session: AsyncSession, project_id: uuid.UUID) -> Workspace:
    """The shared workspace a project gets when it is created."""
    return await _builtin(session, "Shared", project_id, None)


async def private_workspace(
    session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID
) -> Workspace:
    """The private workspace a member gets on joining a project."""
    return await _builtin(session, "Mine", project_id, user_id)


async def _builtin(
    session: AsyncSession, name: str, project_id: uuid.UUID, user_id: uuid.UUID | None
) -> Workspace:
    return Workspace(
        id=await new_id(session, Workspace),
        project_id=project_id,
        display_name=name,
        user_id=user_id,
        builtin=True,
        created_by=None,
    )


def _names(workspace: Workspace) -> Names:
    """The names in use beside the workspace: the project's shared ones, or its member's
    private ones."""
    return Names(
        "shared workspace" if workspace.user_id is None else "private workspace",
        Workspace,
        (
            Workspace.project_id == workspace.project_id,
            Workspace.user_id.is_not_distinct_from(workspace.user_id),
        ),
    )


def _checked_file(path: str) -> tuple[str, FileType]:
    checked = paths.check_file(path, MAX_PATH_BYTES)
    return checked, file_type(checked)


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
