"""Brings the catalog server in line with PostgreSQL: who is in a project, and its grants.

Each project has two roles there. "All people" has what the grants give the built-in group;
the owners' role reads every catalog, for the project's owners and all platform admins. A
grant to one person or service account goes to their subjects. So a change of people touches
only the roles' members, and the objects that those who leave had grants on; a change of
grants touches only its object.

A grant names its object, and the catalog server knows objects by place. So each time a grant
is applied its object is looked up by name, and the grant remembers the place: access is taken
away there, also when the object has another name by then.

What runs create, rename and drop, nobody tells: `check_catalog` finds it, after each run
(after_runs.py).
"""

import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from itertools import batched
from typing import NamedTuple
from uuid import UUID

import anyio
from sqlalchemy import and_, delete, func, insert, not_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.models import CheckedObject, Grant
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
from control_plane.ports import CatalogServer, CatalogServerError, Namespace
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User

logger = logging.getLogger(__name__)

# Serializes changes of people and grants (pg_advisory_xact_lock): each one writes to the
# catalog server what it reads here, so two at once could leave the older state there.
LOCK_ID = 0x7464_6772_616E  # "tdgran"


class GrantedObject(NamedTuple):
    """What a grant is on, by name, and the place where it was applied last. A copy: it stays
    when the grant goes."""

    project_id: UUID
    catalog_id: UUID
    namespace: str | None = None
    table_name: str | None = None
    applied_to: str | None = None


def objects_of(grants: Iterable[Grant]) -> list[GrantedObject]:
    """What these grants are on, for a `commit_…`. Without the catalogs that the catalog server
    does not have yet: one gets its grants when it is made (catalogs/service.py)."""
    return [
        GrantedObject(g.project_id, g.catalog_id, g.namespace, g.table_name, g.applied_to)
        for g in grants
        if g.catalog.status == CatalogStatus.ACTIVE
    ]


def grant_name(namespace: Namespace) -> str:
    """A namespace as grants name it."""
    return ".".join(namespace).lower()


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

    async def granted_to(self, user_id: UUID) -> list[GrantedObject]:
        """What this person or service account has a grant on. Read it before their
        memberships go, for the `commit_…` after it: their grants go too."""
        grants = await self.session.scalars(
            select(Grant).where(Grant.user_id == user_id).order_by(Grant.id)
        )
        return objects_of(grants)

    async def commit_members(
        self, *project_ids: UUID, objects: Sequence[GrantedObject] = ()
    ) -> None:
        """Commits a change of who is in these projects, or owns them, and of the grants on
        `objects`."""
        apply_grants = self._applying(objects)

        async def apply() -> None:
            for project_id in await self._active_projects(project_ids):
                await self.apply_members(project_id)
            await apply_grants()

        await self._commit(apply)

    async def commit_platform_admins(
        self, *, operators: bool = True, objects: Sequence[GrantedObject] = ()
    ) -> None:
        """Commits a change of who is a platform admin: they read every project's catalogs. As
        `operators` they may also do everything on the catalog server, with a token of their
        own (catalog_server/router.py). And of the grants on `objects`."""
        apply_grants = self._applying(objects)

        async def apply() -> None:
            if operators:
                await self._apply_operators()
            for project_id in await self._active_projects():
                await self.apply_members(project_id)
            await apply_grants()

        await self._commit(apply)

    async def commit_grants(
        self, objects: Sequence[GrantedObject], *, losing_write: ProjectSubject | None = None
    ) -> None:
        """Commits a change of the grants on `objects`.

        `losing_write` is the writing subject of who may write less than before. What its runs
        created is theirs on the catalog server, and stays open to them without a grant. So it
        loses everything there, and gets back what its grants give, on other objects too: a run
        that uses one at that moment may be refused.
        """
        if losing_write is not None and losing_write.user_id is not None:
            objects = [*objects, *await self.granted_to(losing_write.user_id)]
        apply_grants = self._applying(objects)

        async def apply() -> None:
            if losing_write is not None:
                await self.catalog_server.forget_subject(losing_write)
            await apply_grants()

        await self._commit(apply)

    async def commit_namespace(self, catalog: Catalog, namespace: Namespace) -> None:
        """Applies the grants that waited for this namespace, which was just made."""
        await self.lock()
        waiting = await self.session.scalars(
            select(Grant).where(
                Grant.catalog_id == catalog.id,
                Grant.namespace == grant_name(namespace),
                Grant.table_name.is_(None),
            )
        )
        if objects := objects_of(waiting):
            await self.commit_grants(objects)

    async def commit_dropped_namespace(self, catalog: Catalog, namespace: Namespace) -> None:
        """Deletes the grants on a namespace that was just dropped, and on all that was in
        it."""
        name = grant_name(namespace)
        inside = and_(
            Grant.catalog_id == catalog.id,
            or_(Grant.namespace == name, func.starts_with(Grant.namespace, f"{name}.")),
        )
        # A table may have moved to another namespace before: its access goes as well.
        objects = objects_of(await self.session.scalars(select(Grant).where(inside)))
        await self.session.execute(delete(Grant).where(inside))
        await self.commit_grants(objects)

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
            grants = await self.session.scalars(select(Grant).where(Grant.project_id == project_id))
            # Every catalog: the owners' role reads those without a grant too.
            objects = [GrantedObject(project_id, catalog_id) for catalog_id in catalogs]
            await self._applying([*objects, *objects_of(grants)])()
            await self.session.commit()
        return len(projects)

    async def check_catalog(self, project_id: UUID, catalog_id: UUID) -> None:
        """Puts right what changed in the catalog without us, as runs do. Whoever created a
        namespace, table or view has no more access to it than the grants give, and each grant
        works on what has its name now. Looks only at what is new since the last check, and at
        what has another name. Neither locks nor commits."""
        found = await self.catalog_server.list_objects(catalog_id)
        names = {
            place: GrantedObject(
                project_id, catalog_id, grant_name(namespace), table and table.lower()
            )
            for place, (namespace, table) in found.items()
        }
        places = {name: place for place, name in names.items()}
        checked = set(
            await self.session.scalars(
                select(CheckedObject.place).where(CheckedObject.catalog_id == catalog_id)
            )
        )
        new = names.keys() - checked
        to_apply = {place: names[place] for place in new}
        granted = await self.session.execute(
            select(Grant.namespace, Grant.table_name, Grant.applied_to).where(
                Grant.catalog_id == catalog_id, Grant.namespace.is_not(None)
            )
        )
        moved = {
            name
            for namespace, table, applied_to in granted
            if places.get(name := GrantedObject(project_id, catalog_id, namespace, table))
            != applied_to
        }
        for name in moved:
            for place in await self._note(name, places.get(name)):
                to_apply[place] = name
        for place, name in to_apply.items():
            await self._apply_at(place, name)
        of_catalog = CheckedObject.catalog_id == catalog_id
        for gone in batched(checked - names.keys(), 1000, strict=False):
            await self.session.execute(
                delete(CheckedObject).where(of_catalog, CheckedObject.place.in_(gone))
            )
        if new:
            await self.session.execute(
                insert(CheckedObject), [{"catalog_id": catalog_id, "place": p} for p in new]
            )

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
        await self._applying([GrantedObject(project_id, catalog_id)])()

    def _applying(self, objects: Iterable[GrantedObject]) -> Callable[[], Awaitable[None]]:
        """What gives everyone what they have on these objects at that moment, and nothing
        else. Called again, after a rollback, it also does so where only the first call found
        them."""
        places = {o.applied_to: o for o in objects if o.applied_to is not None}
        names = dict.fromkeys(o._replace(applied_to=None) for o in objects)

        async def apply() -> None:
            for name in names:
                for place in await self._find(name):
                    places[place] = name
            for place, name in places.items():
                await self._apply_at(place, name)

        return apply

    async def _find(self, name: GrantedObject) -> set[str]:
        """Looks up where the object of this name is now, for `_note`."""
        levels = tuple(name.namespace.split(".")) if name.namespace else ()
        place = await self.catalog_server.find_object(name.catalog_id, levels, name.table_name)
        return await self._note(name, place)

    async def _note(self, name: GrantedObject, place: str | None) -> set[str]:
        """Notes on the grants of this name that its object is at `place`. Returns that place,
        and those where these grants were applied before."""
        of_name = and_(
            Grant.catalog_id == name.catalog_id,
            Grant.namespace == name.namespace,
            Grant.table_name == name.table_name,
        )
        before = await self.session.scalars(
            select(Grant.applied_to).where(of_name, Grant.applied_to.is_not(None))
        )
        places = {p for p in before if p is not None}
        await self.session.execute(update(Grant).where(of_name).values(applied_to=place))
        if place is not None:
            places.add(place)
            # It had another name before, whose grants do not follow it.
            await self.session.execute(
                update(Grant)
                .where(Grant.applied_to == place, not_(of_name))
                .values(applied_to=None)
            )
        return places

    async def _apply_at(self, place: str, name: GrantedObject) -> None:
        """Gives everyone what the grants applied to this place give them, and nothing else."""
        project_id = name.project_id
        access: dict[ProjectSubject | SubjectRole, Access] = {}
        if name.namespace is None:
            access[owners(project_id)] = Access.READ
        rows = await self.session.execute(
            select(Grant.access, Grant.user_id, User.email)
            .outerjoin(User, User.id == Grant.user_id)
            .where(Grant.applied_to == place)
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
        await self.catalog_server.set_access(project_id, place, access)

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
            # Keeps where the grants are applied now.
            await self.session.commit()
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
