"""Brings the catalog server in line with PostgreSQL: who is in a project, and its grants.

Each project has two roles there. "All people" has what the grants give the built-in group;
the owners' role reads every catalog, for the project's owners and all platform admins. So a
change of people touches only the roles' members, and a change of grants only a catalog.
"""

import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.models import Grant, ReceiverKind
from control_plane.issuer.subjects import (
    ADMIN_PREFIX,
    Access,
    ProjectSubject,
    admin_subject,
    all_people,
    owners,
)
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import CatalogServer, CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User

logger = logging.getLogger(__name__)

# Serializes changes of people and grants (pg_advisory_xact_lock): each one writes to the
# catalog server what it reads here, so two at once could leave the older state there.
LOCK_ID = 0x7464_6772_616E  # "tdgran"


class AccessApplier:
    """Applies the changes of one database session to the catalog server.

    A change goes: `lock`, change the rows, then a `commit_…`. That applies the new state and
    commits. If the catalog server refuses or is unreachable, nothing is kept: the rows are
    rolled back, and what was applied already is put back.
    """

    def __init__(
        self, session: AsyncSession, catalog_server: CatalogServer, *, login_enabled: bool
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.login_enabled = login_enabled

    async def lock(self) -> None:
        """Waits for other changes, until this transaction ends. Read what the change depends
        on after it."""
        await self.session.execute(select(func.pg_advisory_xact_lock(LOCK_ID)))

    async def commit_members(self, *project_ids: UUID) -> None:
        """Commits a change of who is in these projects, or owns them."""

        async def apply() -> None:
            for project_id in await self._active_projects(project_ids):
                await self.apply_members(project_id)

        await self._commit(apply)

    async def commit_platform_admins(self, *, operators: bool = True) -> None:
        """Commits a change of who is a platform admin: they read every project's catalogs. As
        `operators` they may also do everything on the catalog server, with a token of their
        own (catalog_server/router.py)."""

        async def apply() -> None:
            if operators:
                await self._apply_operators()
            for project_id in await self._active_projects():
                await self.apply_members(project_id)

        await self._commit(apply)

    async def commit_catalog(self, catalog: Catalog) -> None:
        """Commits a change of the grants on `catalog`. One that is not active yet gets them
        when it is made (catalogs/service.py)."""
        project_id, catalog_id = catalog.project_id, catalog.id
        active = catalog.status == CatalogStatus.ACTIVE

        async def apply() -> None:
            if active:
                await self.apply_catalog(project_id, catalog_id)

        await self._commit(apply)

    async def apply_everything(self) -> int:
        """Applies the platform admins, and every project's people and grants. Commits as it
        goes, so that changes wait for one project at most. Returns how many projects."""
        await self.lock()
        await self._apply_operators()
        projects = await self._active_projects()
        await self.session.commit()
        for project_id in projects:
            await self.lock()
            await self.apply_members(project_id)
            catalogs = await self.session.scalars(
                select(Catalog.id).where(
                    Catalog.project_id == project_id, Catalog.status == CatalogStatus.ACTIVE
                )
            )
            for catalog_id in catalogs.all():
                await self.apply_catalog(project_id, catalog_id)
            await self.session.commit()
        return len(projects)

    async def apply_members(self, project_id: UUID) -> None:
        """Puts everyone in the project's roles who belongs there now, and nobody else."""
        rows = await self.session.execute(
            select(ProjectMember.user_id, ProjectMember.role)
            .join(User, User.id == ProjectMember.user_id)
            # Not its service accounts.
            .where(ProjectMember.project_id == project_id, User.email.is_not(None))
        )
        people = {user_id: role for user_id, role in rows}
        admins = await self.session.scalars(select(User.id).where(User.is_platform_admin))
        reading_all: set[UUID | None] = {
            *(user_id for user_id, role in people.items() if role == ProjectRole.OWNER),
            *admins,
        }
        if not self.login_enabled:
            reading_all.add(None)  # the local user

        def readers(user_ids: set[UUID | None]) -> set[ProjectSubject]:
            return {ProjectSubject(project_id, user_id, Access.READ) for user_id in user_ids}

        await self.catalog_server.set_role_members(all_people(project_id), readers({*people}))
        await self.catalog_server.set_role_members(owners(project_id), readers(reading_all))

    async def apply_catalog(self, project_id: UUID, catalog_id: UUID) -> None:
        """Gives the project's roles what they have on the catalog now, and nothing else."""
        given = await self.session.scalar(
            select(Grant.access).where(
                Grant.catalog_id == catalog_id, Grant.receiver == ReceiverKind.ALL_PEOPLE
            )
        )
        await self.catalog_server.set_role_access(catalog_id, owners(project_id), Access.READ)
        await self.catalog_server.set_role_access(catalog_id, all_people(project_id), given)

    async def _apply_operators(self) -> None:
        """Makes exactly the platform admins operators."""
        admin_ids = await self.session.scalars(select(User.id).where(User.is_platform_admin))
        admins = {admin_subject(user_id) for user_id in admin_ids}
        # Only subjects of platform admins: the control plane is an operator too.
        current = {s for s in await self.catalog_server.operators() if s.startswith(ADMIN_PREFIX)}
        for subject in sorted(admins - current):
            await self.catalog_server.set_operator(subject, True)
        for subject in sorted(current - admins):
            await self.catalog_server.set_operator(subject, False)

    async def _active_projects(self, among: tuple[UUID, ...] | None = None) -> list[UUID]:
        """The projects the catalog server has, of these or of all. Another one gets its
        roles when it is made (projects/service.py)."""
        query = select(Project.id).where(Project.status == ProjectStatus.ACTIVE)
        if among is not None:
            query = query.where(Project.id.in_(among))
        return list(await self.session.scalars(query.order_by(Project.id)))

    async def _commit(self, apply: Callable[[], Awaitable[None]]) -> None:
        await self.session.flush()
        try:
            await apply()
        except CatalogServerError as exc:
            await self.session.rollback()
            await self._put_back(apply)
            raise CatalogServerError(f"Nothing was changed: {exc}") from exc
        await self.session.commit()

    async def _put_back(self, apply: Callable[[], Awaitable[None]]) -> None:
        """Applies again, after a rollback: what the rows say is the state before."""
        try:
            await self.lock()
            await apply()
        except CatalogServerError as exc:
            logger.warning(
                "Part of a refused change may still apply on the catalog server (%s): the next "
                "start puts it right",
                exc,
            )
        finally:
            await self.session.rollback()


async def reapply(open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool) -> None:
    """Applies everything, to repair what a change that stopped halfway left behind.
    Idempotent."""
    async with open_db() as session:
        applier = AccessApplier(session, catalog_server, login_enabled=login_enabled)
        projects = await applier.apply_everything()
    logger.info("Access reapplied to the catalog server: %d project(s)", projects)


async def keep_reapplying(
    open_db: OpenDb,
    catalog_server: CatalogServer,
    *,
    login_enabled: bool,
    wait: float = 2,
    max_wait: float = 30,
) -> None:
    """`reapply`, tried again until it succeeds: the catalog server may still be starting."""
    while True:
        try:
            await reapply(open_db, catalog_server, login_enabled=login_enabled)
            return
        except CatalogServerError as exc:
            logger.info("Access cannot be reapplied to the catalog server yet (%s)", exc)
        await anyio.sleep(wait)
        wait = min(wait * 2, max_wait)
