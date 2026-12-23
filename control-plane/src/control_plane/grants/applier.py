"""Brings the catalog server in line with PostgreSQL: who is in a project, and its grants.

Each project has two roles there. "All people" has what the grants give the built-in group;
the owners' role reads every catalog, for the project's owners and all platform admins. A
grant to one person or service account goes to their subjects. So a change of people touches
only the roles' members, and the catalogs that those who leave had grants on; a change of
grants touches only a catalog.
"""

import logging
from collections.abc import Awaitable, Callable, Sequence
from uuid import UUID

import anyio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import (
    ADMIN_PREFIX,
    Access,
    ProjectSubject,
    SubjectRole,
    admin_subject,
    all_people,
    owners,
    subjects_of,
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

    async def granted_to(self, user_id: UUID) -> Sequence[Catalog]:
        """The catalogs with a grant to this person or service account. Read them before
        their memberships go, for the `commit_…` after it: their grants go too."""
        found = await self.session.scalars(
            select(Catalog)
            .join(Grant, Grant.catalog_id == Catalog.id)
            .where(Grant.user_id == user_id)
            .order_by(Catalog.id)
        )
        return found.all()

    async def commit_members(self, *project_ids: UUID, catalogs: Sequence[Catalog] = ()) -> None:
        """Commits a change of who is in these projects, or owns them, and of the grants on
        `catalogs`."""
        active = _active(catalogs)

        async def apply() -> None:
            for project_id in await self._active_projects(project_ids):
                await self.apply_members(project_id)
            await self._apply_catalogs(active)

        await self._commit(apply)

    async def commit_platform_admins(
        self, *, operators: bool = True, catalogs: Sequence[Catalog] = ()
    ) -> None:
        """Commits a change of who is a platform admin: they read every project's catalogs. As
        `operators` they may also do everything on the catalog server, with a token of their
        own (catalog_server/router.py). And of the grants on `catalogs`."""
        active = _active(catalogs)

        async def apply() -> None:
            if operators:
                await self._apply_operators()
            for project_id in await self._active_projects():
                await self.apply_members(project_id)
            await self._apply_catalogs(active)

        await self._commit(apply)

    async def commit_catalogs(self, *catalogs: Catalog, losing_write: User | None = None) -> None:
        """Commits a change of the grants on `catalogs`.

        `losing_write` may write less than before. What its runs created is theirs on the
        catalog server, and stays open to them without a grant. So its writing subject loses
        everything there, and gets back what its grants give, on the other catalogs too: a
        run that uses one at that moment may be refused.
        """
        forgotten = None
        if losing_write is not None:
            others = await self.granted_to(losing_write.id)
            catalogs = (*catalogs, *(c for c in others if c not in catalogs))
            forgotten = subjects_of(
                catalogs[0].project_id,
                losing_write.id,
                is_service_account=losing_write.email is None,
            )[Access.WRITE]
        active = _active(catalogs)

        async def apply() -> None:
            if forgotten is not None:
                await self.catalog_server.forget_subject(forgotten)
            await self._apply_catalogs(active)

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
        """Gives everyone what they have on the catalog now, and nothing else."""
        access: dict[ProjectSubject | SubjectRole, Access] = {owners(project_id): Access.READ}
        rows = await self.session.execute(
            select(Grant.access, Grant.user_id, User.email)
            .outerjoin(User, User.id == Grant.user_id)
            .where(Grant.catalog_id == catalog_id)
        )
        for given, user_id, email in rows:
            if user_id is None:
                access[all_people(project_id)] = given
                continue
            is_account = email is None
            subjects = subjects_of(project_id, user_id, is_service_account=is_account)
            access[subjects[Access.READ]] = Access.READ
            # Runs sign in as this one, also those of an account that may only read.
            if is_account or given is Access.WRITE:
                access[subjects[Access.WRITE]] = given
        await self.catalog_server.set_catalog_access(project_id, catalog_id, access)

    async def _apply_catalogs(self, catalogs: Sequence[tuple[UUID, UUID]]) -> None:
        for project_id, catalog_id in catalogs:
            await self.apply_catalog(project_id, catalog_id)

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


def _active(catalogs: Sequence[Catalog]) -> list[tuple[UUID, UUID]]:
    """The project and id of those the catalog server has, read before a rollback could take
    them. Another one gets its grants when it is made (catalogs/service.py)."""
    return [(c.project_id, c.id) for c in catalogs if c.status == CatalogStatus.ACTIVE]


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
