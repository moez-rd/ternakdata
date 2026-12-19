"""Published versions of a transformation whose code is in a workspace.

An owner publishes the code's folder of the project's shared workspace: its files' paths
and blob hashes become the next version. A run runs the latest version when it starts,
and records which; editing the files changes nothing until the next publish.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import ConflictError, InvalidRequestError, TooLargeError
from control_plane.runs.models import Run
from control_plane.transformations.code_sources.base import PublishedCode
from control_plane.transformations.code_sources.registry import CODE_SOURCES, code_settings
from control_plane.transformations.code_sources.workspace import WorkspaceSettings
from control_plane.transformations.models import (
    Transformation,
    TransformationVersion,
    TransformationVersionFile,
)
from control_plane.workspaces.models import WorkspaceBlob, WorkspaceFile
from control_plane.workspaces.service import shared_folder_files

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
    # The code's folder or main file is not the version's.
    location_changed: bool

    @property
    def any(self) -> bool:
        return bool(self.added or self.changed or self.removed or self.location_changed)


def no_version(transformation: Transformation) -> str:
    return f"{transformation.label} has no published version: an owner publishes its code first"


def workspace_code(transformation: Transformation) -> WorkspaceSettings:
    """The transformation's code settings. Raises InvalidRequestError for code that is not
    published."""
    code = code_settings(transformation.code)
    if not isinstance(code, WorkspaceSettings):
        title = CODE_SOURCES[transformation.code["kind"]].title
        raise InvalidRequestError(
            f"{transformation.label} takes its code from a {title.lower()}: only code from "
            "a workspace is published"
        )
    return code


async def publish(
    session: AsyncSession, transformation: Transformation, published_by: uuid.UUID | None
) -> TransformationVersion:
    """Publishes the code's folder as the next version, and commits.

    Raises InvalidRequestError when the folder has no main file, TooLargeError when it is
    too large, and ConflictError when nothing changed since the latest version.
    """
    code = workspace_code(transformation)
    # One publish of a transformation at a time, so numbers do not clash; then the
    # workspace, so the folder stays as read.
    await session.refresh(transformation, ["published_version"], with_for_update=True)
    files = await _folder_files(session, transformation, code, lock=True)
    if code.main not in files:
        where = f"folder {code.folder}" if code.folder else "the top folder"
        raise InvalidRequestError(
            f"The main file {code.main} is not in {where} of the shared workspace"
        )
    size = sum(file.size for file in files.values())
    if size > MAX_VERSION_SIZE:
        raise TooLargeError(
            f"A version holds at most {MAX_VERSION_SIZE} bytes; folder {code.folder} holds {size}"
        )
    latest = await _latest(session, transformation)
    if latest is not None and not _compare(code, files, *latest).any:
        raise ConflictError(f"Nothing changed since version {latest[0].number}")
    version = TransformationVersion(
        transformation_id=transformation.id,
        number=(transformation.published_version or 0) + 1,
        folder=code.folder,
        main=code.main,
        file_count=len(files),
        size=size,
        published_by=published_by,
    )
    session.add(version)
    transformation.published_version = version.number
    await session.flush()
    session.add_all(
        TransformationVersionFile(
            transformation_id=transformation.id,
            number=version.number,
            path=path,
            hash=file.hash,
            size=file.size,
        )
        for path, file in files.items()
    )
    await session.commit()
    await session.refresh(version, ["publisher"])
    return version


async def changes(session: AsyncSession, transformation: Transformation) -> Changes:
    code = workspace_code(transformation)
    files = await _folder_files(session, transformation, code)
    latest = await _latest(session, transformation)
    if latest is None:
        return Changes(None, sorted(files), [], [], location_changed=False)
    return _compare(code, files, *latest)


async def list_versions(
    session: AsyncSession, transformation: Transformation
) -> Sequence[TransformationVersion]:
    """The latest first."""
    versions = await session.scalars(
        select(TransformationVersion)
        .where(TransformationVersion.transformation_id == transformation.id)
        .order_by(TransformationVersion.number.desc())
    )
    return versions.all()


async def version_files(
    session: AsyncSession, transformation: Transformation, number: int
) -> Sequence[TransformationVersionFile]:
    files = await session.scalars(
        select(TransformationVersionFile)
        .where(
            TransformationVersionFile.transformation_id == transformation.id,
            TransformationVersionFile.number == number,
        )
        .order_by(TransformationVersionFile.path)
    )
    return files.all()


async def published_code(
    session: AsyncSession, transformation: Transformation, run: Run
) -> PublishedCode | None:
    """The files of the version the run runs: the latest when it starts, which the run
    records (the caller commits). None when no version is published."""
    number = run.code_version or transformation.published_version
    if number is None:
        return None
    run.code_version = number
    rows = await session.execute(
        select(TransformationVersionFile.path, WorkspaceBlob.content)
        .join(WorkspaceBlob, WorkspaceBlob.hash == TransformationVersionFile.hash)
        .where(
            TransformationVersionFile.transformation_id == transformation.id,
            TransformationVersionFile.number == number,
        )
    )
    # Workspace files are UTF-8 text: file types check it on every save.
    return PublishedCode(number, {path: content.decode() for path, content in rows})


async def _folder_files(
    session: AsyncSession,
    transformation: Transformation,
    code: WorkspaceSettings,
    *,
    lock: bool = False,
) -> dict[str, WorkspaceFile]:
    """The folder's files, by path relative to it."""
    prefix = f"{code.folder}/" if code.folder else ""
    files = await shared_folder_files(session, transformation.project_id, prefix, lock=lock)
    return {file.path.removeprefix(prefix): file for file in files}


async def _latest(
    session: AsyncSession, transformation: Transformation
) -> tuple[TransformationVersion, dict[str, str]] | None:
    """The latest version, and its files' hashes by path."""
    if transformation.published_version is None:
        return None
    version = await session.get_one(
        TransformationVersion, (transformation.id, transformation.published_version)
    )
    files = await version_files(session, transformation, version.number)
    return version, {file.path: file.hash for file in files}


def _compare(
    code: WorkspaceSettings,
    files: dict[str, WorkspaceFile],
    version: TransformationVersion,
    published: dict[str, str],
) -> Changes:
    return Changes(
        version=version.number,
        added=sorted(files.keys() - published.keys()),
        changed=sorted(
            path for path in files.keys() & published.keys() if files[path].hash != published[path]
        ),
        removed=sorted(published.keys() - files.keys()),
        location_changed=(code.folder, code.main) != (version.folder, version.main),
    )
