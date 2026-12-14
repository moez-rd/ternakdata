"""Content of workspace files: Git blob hashes, storing blobs, and deleting unused ones."""

import hashlib
import logging
from datetime import timedelta
from typing import Any, cast

import anyio
from sqlalchemy import CursorResult, delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import OpenDb
from control_plane.workspaces.models import WorkspaceBlob, WorkspaceFile

logger = logging.getLogger(__name__)

# How often the cleanup looks for unused blobs.
CLEANUP_INTERVAL = timedelta(minutes=15)
# A blob unused for less than this stays: a save may be about to use it.
GRACE = timedelta(hours=1)


def git_hash(content: bytes) -> str:
    """The hash Git gives the content as a blob: `git hash-object` prints the same."""
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


async def store(session: AsyncSession, content: bytes) -> str:
    """Stores the content once, whoever else holds it, and returns its hash."""
    digest = git_hash(content)
    statement = insert(WorkspaceBlob).values(hash=digest, content=content, size=len(content))
    await session.execute(
        statement.on_conflict_do_update(index_elements=["hash"], set_={"used_at": func.now()})
    )
    return digest


async def read(session: AsyncSession, digest: str) -> bytes:
    content = await session.scalar(
        select(WorkspaceBlob.content).where(WorkspaceBlob.hash == digest)
    )
    assert content is not None, "a file's blob is kept while the file uses it"
    return content


async def delete_unused_blobs(open_db: OpenDb) -> int:
    """Deletes the blobs no file uses, past GRACE; returns how many."""
    async with open_db() as session:
        result = cast(
            CursorResult[Any],
            await session.execute(
                delete(WorkspaceBlob).where(
                    WorkspaceBlob.used_at < func.now() - GRACE,
                    ~exists().where(WorkspaceFile.hash == WorkspaceBlob.hash),
                )
            ),
        )
        await session.commit()
        return result.rowcount


async def keep_deleting_unused_blobs(open_db: OpenDb) -> None:
    """Runs delete_unused_blobs every CLEANUP_INTERVAL, for as long as the control plane
    runs."""
    while True:
        try:
            if deleted := await delete_unused_blobs(open_db):
                logger.info("deleted %d unused workspace blobs", deleted)
        except Exception:
            logger.exception("could not delete the unused workspace blobs")
        await anyio.sleep(CLEANUP_INTERVAL.total_seconds())
