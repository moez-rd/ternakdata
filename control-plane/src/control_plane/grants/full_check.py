"""Compares all access on the catalog server with PostgreSQL, and makes it match.

At every start and every hour. It finds what anyone changed there without us: on every catalog,
namespace, table and view, on the projects and the server, in the roles, and in who is known
there. What a change that stopped halfway left behind goes the same way.

It holds up nobody for long: it takes the lock of changes (applier.py) for a few objects at a
time, and reads what belongs there after that. So a change made meanwhile counts. And it rests
between them, as it keeps OpenFGA and PostgreSQL busy, which queries need too.
"""

import logging
import time
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from uuid import UUID

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.db import OpenDb
from control_plane.grants.applier import AccessApplier, describe
from control_plane.ports import (
    AccessFix,
    CatalogServer,
    CatalogServerError,
    CatalogServerUnreachableError,
)

logger = logging.getLogger(__name__)

# Held during a check (pg_try_advisory_xact_lock): of several control planes, one checks.
CHECK_LOCK_ID = 0x7464_6368_6563  # "tdchec"

INTERVAL = 3600.0
MAX_WAIT = 300.0
# After each batch of objects it rests this many times as long as that took: it works a quarter
# of the time.
REST = 3


class FullCheck:
    def __init__(
        self, open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
    ) -> None:
        self._open_db = open_db
        self._catalog_server = catalog_server
        self._login_enabled = login_enabled
        self._objects = 0
        self._repairs = 0
        self._done = True

    async def run(self) -> bool:
        """Returns whether all of it worked: a project or an object that the catalog server
        refuses does not hold up the others. Raises CatalogServerUnreachableError."""
        async with self._open_db() as session:
            lock = select(func.pg_try_advisory_xact_lock(CHECK_LOCK_ID))
            if not await session.scalar(lock):
                logger.info("Access is being checked by another control plane")
                return True
            return await self._check()

    async def _check(self) -> bool:
        started = time.monotonic()
        async with self._locked() as applier:
            self._report("the catalog server", await applier.apply_operators())
            projects = await applier.active_projects()
        for project_id in projects:
            try:
                await self._check_project(project_id)
            except CatalogServerUnreachableError:
                raise
            except CatalogServerError as exc:
                logger.warning("Access to project %s could not be checked: %s", project_id, exc)
                self._done = False
            except Exception:
                logger.exception("Access to project %s could not be checked", project_id)
                self._done = False
        # Last: what they had is reported with its object before.
        async with self._locked() as applier:
            known = await applier.known_subjects()
            for subject in await self._catalog_server.forget_others(known):
                self._repairs += 1
                logger.warning("Access repaired: deleted %s, who belongs to nobody", subject)
        logger.info(
            "Access checked in %.1f s: %d project(s), %d object(s) read, %d repair(s)",
            time.monotonic() - started,
            len(projects),
            self._objects,
            self._repairs,
        )
        return self._done

    async def _check_project(self, project_id: UUID) -> None:
        async with self._locked() as applier:
            # It may have been deleted since.
            if not await applier.active_projects(project_id):
                return
            members = await applier.role_members(project_id)
            fixes = await self._catalog_server.set_roles(project_id, members)
            self._report(f"project {project_id}", fixes)
            catalogs = await applier.active_catalogs(project_id)
        for catalog_id in catalogs:
            await self._check_catalog(project_id, catalog_id)

    async def _check_catalog(self, project_id: UUID, catalog_id: UUID) -> None:
        async with self._locked() as applier:
            if catalog_id not in await applier.active_catalogs(project_id):
                return
            if await self._catalog_server.manage_access(catalog_id):
                self._repairs += 1
                logger.warning("Access repaired on catalog %s: managed access is on", catalog_id)
            for on, fix in await applier.apply_catalog(project_id, catalog_id):
                self._report(describe(on), [fix])
        self._objects += 1
        async with self._open_db() as session:
            applier = self._applier(session)
            async for batch in applier.check_catalog(project_id, catalog_id, everything=True):
                self._objects += batch.objects
                for on, fix in batch.fixes:
                    logger.info("Access set on %s: %s", describe(on), fix)
                for on, fix in batch.repairs:
                    self._report(describe(on), [fix])
                if batch.failed:
                    self._done = False
                await anyio.sleep(REST * batch.seconds)

    @asynccontextmanager
    async def _locked(self) -> AsyncGenerator[AccessApplier]:
        """One step: no access changes during it."""
        async with self._open_db() as session:
            applier = self._applier(session)
            await applier.lock()
            yield applier
            await session.commit()

    def _applier(self, session: AsyncSession) -> AccessApplier:
        return AccessApplier(session, self._catalog_server, login_enabled=self._login_enabled)

    def _report(self, on: str, fixes: Iterable[AccessFix]) -> None:
        for fix in fixes:
            self._repairs += 1
            logger.warning("Access repaired on %s: %s", on, fix)


async def check_everything(
    open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
) -> bool:
    return await FullCheck(open_db, catalog_server, login_enabled=login_enabled).run()


async def keep_checking_everything(
    open_db: OpenDb,
    catalog_server: CatalogServer,
    *,
    login_enabled: bool,
    first_wait: float = 2,
) -> None:
    """Runs check_everything now and every hour, for as long as the control plane runs; sooner
    again after one that failed."""
    wait = first_wait
    while True:
        try:
            done = await check_everything(open_db, catalog_server, login_enabled=login_enabled)
        except CatalogServerError as exc:
            logger.warning("Access could not be checked, trying again: %s", exc)
            done = False
        except Exception:
            logger.exception("Access could not be checked, trying again")
            done = False
        if done:
            wait = first_wait
            await anyio.sleep(INTERVAL)
        else:
            await anyio.sleep(wait)
            wait = min(wait * 2, MAX_WAIT)
