"""Queueing environments to be built, whether runs may use one, and deleting unused ones.

Orchestrators build them (orchestrator/src/builder.rs) and remove the Docker volume of an
environment once its row is gone.
"""

import logging
from collections.abc import Sequence
from datetime import timedelta
from typing import Any, cast

import anyio
from sqlalchemy import CursorResult, delete, exists, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from control_plane.db import OpenDb
from control_plane.environments.models import QUEUED_CHANNEL, Environment, EnvironmentStatus
from control_plane.environments.requirements import lockfile_hash

logger = logging.getLogger(__name__)

# How often the cleanup looks for unused environments.
CLEANUP_INTERVAL = timedelta(minutes=15)


async def ensure(session: AsyncSession, lockfile: str) -> str:
    """The hash of the lockfile's environment, queued to be built unless it is built or
    being built already. One that failed is queued again. Orchestrators hear of it when
    the transaction commits."""
    digest = lockfile_hash(lockfile)
    statement = insert(Environment).values(
        hash=digest, lockfile=lockfile, status=EnvironmentStatus.QUEUED
    )
    queued = await session.scalar(
        statement.on_conflict_do_update(
            index_elements=["hash"],
            set_={
                "status": EnvironmentStatus.QUEUED,
                "log": "",
                "error": None,
                "worker_id": None,
                "lease_expires_at": None,
                "started_at": None,
                "finished_at": None,
            },
            where=Environment.status == EnvironmentStatus.FAILED,
        ).returning(Environment.hash)
    )
    if queued is not None:
        await session.execute(select(func.pg_notify(QUEUED_CHANNEL, digest)))
    return digest


def not_ready(environment: Environment, version: int) -> str | None:
    """Why runs of `version` cannot use its environment yet, or None when they can."""
    match environment.status:
        case EnvironmentStatus.READY:
            return None
        case EnvironmentStatus.FAILED:
            return (
                f"The packages of version {version} could not be installed: its build log "
                "says why. Publish again to install them again"
            )
        case EnvironmentStatus.QUEUED | EnvironmentStatus.BUILDING:
            return (
                f"The packages of version {version} are still being installed: run it once they are"
            )


# The hash column of a table whose rows use environments, such as published versions.
Holder = InstrumentedAttribute[str | None]


async def delete_unused(open_db: OpenDb, holders: Sequence[Holder]) -> int:
    """Deletes the environments no row of `holders` uses; returns how many."""
    unused = [~exists().where(holder == Environment.hash) for holder in holders]
    async with open_db() as session:
        result = cast(CursorResult[Any], await session.execute(delete(Environment).where(*unused)))
        await session.commit()
        return result.rowcount


async def keep_deleting_unused(open_db: OpenDb, holders: Sequence[Holder]) -> None:
    """Runs delete_unused every CLEANUP_INTERVAL, for as long as the control plane runs."""
    while True:
        try:
            if deleted := await delete_unused(open_db, holders):
                logger.info("deleted %d unused environments", deleted)
        except Exception:
            # A publish may have taken one up meanwhile: the next round tries again.
            logger.exception("could not delete the unused environments")
        await anyio.sleep(CLEANUP_INTERVAL.total_seconds())
