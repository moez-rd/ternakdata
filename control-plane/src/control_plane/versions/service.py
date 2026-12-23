"""Published versions of a target whose code is in a workspace: a transformation of
workspace code, a Python ingestion, or a script.

Publishing takes the code's folder of the target's workspace: its files' paths and
blob hashes become the next version, and its requirements.txt is resolved into the
lockfile of the version's environment. A run runs the latest version when it starts, once
its environment is built, and records which; editing the files changes nothing until the
next publish.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.code_sources.base import PublishedCode
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.environments import requirements
from control_plane.environments.models import EnvironmentStatus
from control_plane.environments.service import ensure, not_ready
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError, TooLargeError
from control_plane.runs.models import Run
from control_plane.targets.execution import RunCannotStart
from control_plane.targets.models import Target
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.workspaces import blobs
from control_plane.workspaces.models import Workspace, WorkspaceBlob, WorkspaceFile
from control_plane.workspaces.service import folder_files

# A version goes to each of its runs in the runner's spec.
MAX_VERSION_SIZE = 50 * 1024**2


@dataclass(frozen=True)
class Changes:
    """What publishing now would change, against the latest version (None before the
    first). Paths are relative to the code's folder."""

    version: int | None
    added: list[str]
    changed: list[str]
    removed: list[str]
    # The code's workspace, folder or main file is not the version's.
    location_changed: bool
    # The version's environment failed to build: publishing again builds it again.
    environment_failed: bool = False

    @property
    def any(self) -> bool:
        return bool(self.added or self.changed or self.removed or self.location_changed)

    @property
    def publishable(self) -> bool:
        return self.any or self.environment_failed


def no_version(target: Target) -> str:
    return f"{target.label} has no published version: publish its code first"


async def check_runnable(session: AsyncSession, target: Target) -> None:
    """Refuses a run of published code before it is queued: InvalidRequestError with no
    version or one whose environment failed to build, ConflictError while it builds."""
    number = target.published_version
    if number is None:
        raise InvalidRequestError(no_version(target))
    version = await session.get_one(TargetVersion, (target.id, number))
    if version.environment is None or not (reason := not_ready(version.environment, number)):
        return
    if version.environment.status == EnvironmentStatus.FAILED:
        raise InvalidRequestError(reason)
    raise ConflictError(reason)


def workspace_code(target: Target) -> WorkspaceSettings:
    """Where the target's code is in the workspace. Raises InvalidRequestError for a target
    whose code is not published."""
    code = target.workspace_code()
    if code is None:
        raise InvalidRequestError(
            f"{target.label} does not take its code from a workspace: only code from a "
            "workspace is published"
        )
    return code


async def publish(
    session: AsyncSession, target: Target, published_by: uuid.UUID | None
) -> TargetVersion:
    """Publishes the code's folder as the next version, with its requirements.txt resolved
    and its environment queued to be built, and commits.

    Raises InvalidRequestError when the folder has no main file or its requirements.txt
    cannot be resolved, TooLargeError when it is too large, and ConflictError when nothing
    changed since the latest version.
    """
    packages = await resolve_packages(session, target)
    # One publish of a target at a time, so numbers do not clash.
    await session.refresh(target, ["published_version"], with_for_update=True)
    version = await add_version(session, target, packages, published_by)
    await session.commit()
    return version


@dataclass(frozen=True)
class Packages:
    """What the folder's requirements.txt asks for: its hash, and its lockfile, if it names
    any package. Both None without the file."""

    requirements_hash: str | None
    lockfile: str | None


async def resolve_packages(session: AsyncSession, target: Target) -> Packages:
    """The first half of publish. It takes a while, so it comes before anything is locked. The
    target needs no row yet. Raises as publish does."""
    files = await _publishable_files(session, target, workspace_code(target))
    file = files.get(requirements.REQUIREMENTS)
    return Packages(file.hash if file else None, await _lockfile(session, file))


async def add_version(
    session: AsyncSession, target: Target, packages: Packages, published_by: uuid.UUID | None
) -> TargetVersion:
    """The second half: adds the next version, and commits nothing. The target has a row by
    now, which no one else publishes. Raises as publish does."""
    code = workspace_code(target)
    # Checked again, and locked, so the folder stays as read.
    files = await _publishable_files(session, target, code, lock=True)
    file = files.get(requirements.REQUIREMENTS)
    if (file.hash if file else None) != packages.requirements_hash:
        raise ConflictError(
            f"{requirements.REQUIREMENTS} changed while its packages were resolved: try again"
        )
    version = TargetVersion(
        target_id=target.id,
        number=(target.published_version or 0) + 1,
        workspace_id=_workspace(target).id,
        workspace_name=_workspace(target).display_name,
        folder=code.folder,
        main=code.main,
        file_count=len(files),
        size=sum(file.size for file in files.values()),
        published_by=published_by,
        environment_hash=await ensure(session, packages.lockfile) if packages.lockfile else None,
    )
    session.add(version)
    target.published_version = version.number
    await session.flush()
    session.add_all(
        TargetVersionFile(
            target_id=target.id,
            number=version.number,
            path=path,
            hash=file.hash,
            size=file.size,
        )
        for path, file in files.items()
    )
    await session.refresh(version, ["publisher", "environment"])
    return version


async def changes(session: AsyncSession, target: Target) -> Changes:
    code = workspace_code(target)
    files = await _folder_files(session, target, code)
    latest = await _latest(session, target)
    if latest is None:
        return Changes(None, sorted(files), [], [], location_changed=False)
    return _compare(target, code, files, *latest)


async def list_versions(session: AsyncSession, target: Target) -> Sequence[TargetVersion]:
    """The latest first."""
    versions = await session.scalars(
        select(TargetVersion)
        .where(TargetVersion.target_id == target.id)
        .order_by(TargetVersion.number.desc())
    )
    return versions.all()


async def version_files(
    session: AsyncSession, target: Target, number: int
) -> Sequence[TargetVersionFile]:
    files = await session.scalars(
        select(TargetVersionFile)
        .where(
            TargetVersionFile.target_id == target.id,
            TargetVersionFile.number == number,
        )
        .order_by(TargetVersionFile.path)
    )
    return files.all()


async def get_version(
    session: AsyncSession, target: Target, number: int
) -> tuple[TargetVersion, Sequence[TargetVersionFile]]:
    """A version with its files, and its environment's lockfile and log loaded. Raises
    NotFoundError when the target has no such version."""
    version = await session.get(TargetVersion, (target.id, number))
    if version is None:
        raise NotFoundError(f"{target.label} has no version {number}")
    if version.environment is not None:
        await session.refresh(version.environment, ["lockfile", "log"])
    return version, await version_files(session, target, number)


async def published_code(session: AsyncSession, target: Target, run: Run) -> PublishedCode | None:
    """The files of the version the run runs: the latest when it starts, which the run
    records (the caller commits). None when no version is published.

    Raises RunCannotStart when the version's environment is not built.
    """
    number = run.code_version or target.published_version
    if number is None:
        return None
    version = await session.get_one(TargetVersion, (target.id, number))
    if version.environment is not None and (reason := not_ready(version.environment, number)):
        raise RunCannotStart(reason)
    run.code_version = number
    rows = await session.execute(
        select(TargetVersionFile.path, WorkspaceBlob.content)
        .join(WorkspaceBlob, WorkspaceBlob.hash == TargetVersionFile.hash)
        .where(
            TargetVersionFile.target_id == target.id,
            TargetVersionFile.number == number,
        )
    )
    # Workspace files are UTF-8 text: file types check it on every save.
    return PublishedCode(
        number,
        version.main,
        {path: content.decode() for path, content in rows},
        environment=version.environment_hash,
    )


async def _folder_files(
    session: AsyncSession,
    target: Target,
    code: WorkspaceSettings,
    *,
    lock: bool = False,
) -> dict[str, WorkspaceFile]:
    """The folder's files, by path relative to it."""
    prefix = f"{code.folder}/" if code.folder else ""
    files = await folder_files(session, _workspace(target), prefix, lock=lock)
    return {file.path.removeprefix(prefix): file for file in files}


async def _latest(
    session: AsyncSession, target: Target
) -> tuple[TargetVersion, dict[str, str]] | None:
    """The latest version, and its files' hashes by path."""
    if target.published_version is None:
        return None
    version = await session.get_one(TargetVersion, (target.id, target.published_version))
    files = await version_files(session, target, version.number)
    return version, {file.path: file.hash for file in files}


def _workspace(target: Target) -> Workspace:
    """The workspace the target's code is in, for a target with workspace_code."""
    assert target.workspace is not None, "workspace code is in a workspace"
    return target.workspace


def _compare(
    target: Target,
    code: WorkspaceSettings,
    files: dict[str, WorkspaceFile],
    version: TargetVersion,
    published: dict[str, str],
) -> Changes:
    return Changes(
        version=version.number,
        added=sorted(files.keys() - published.keys()),
        changed=sorted(
            path for path in files.keys() & published.keys() if files[path].hash != published[path]
        ),
        removed=sorted(published.keys() - files.keys()),
        location_changed=(target.workspace_id, code.folder, code.main)
        != (version.workspace_id, version.folder, version.main),
        environment_failed=version.environment is not None
        and version.environment.status == EnvironmentStatus.FAILED,
    )


async def _publishable_files(
    session: AsyncSession,
    target: Target,
    code: WorkspaceSettings,
    *,
    lock: bool = False,
) -> dict[str, WorkspaceFile]:
    """The folder's files, by path relative to it. Raises InvalidRequestError without the
    main file, TooLargeError when they are too large, and ConflictError when nothing
    changed since the latest version."""
    files = await _folder_files(session, target, code, lock=lock)
    if code.main not in files:
        where = f"folder {code.folder}" if code.folder else "the top folder"
        raise InvalidRequestError(
            f"The main file {code.main} is not in {where} of workspace "
            f"'{_workspace(target).display_name}'"
        )
    size = sum(file.size for file in files.values())
    if size > MAX_VERSION_SIZE:
        raise TooLargeError(
            f"A version holds at most {MAX_VERSION_SIZE} bytes; folder {code.folder} holds {size}"
        )
    latest = await _latest(session, target)
    if latest is not None and not _compare(target, code, files, *latest).publishable:
        raise ConflictError(f"Nothing changed since version {latest[0].number}")
    return files


async def _lockfile(session: AsyncSession, file: WorkspaceFile | None) -> str | None:
    """The lockfile of the folder's requirements.txt; None without one, or without a
    package in it."""
    if file is None:
        return None
    wanted = requirements.parse((await blobs.read(session, file.hash)).decode())
    return await requirements.resolve(wanted) if wanted else None
