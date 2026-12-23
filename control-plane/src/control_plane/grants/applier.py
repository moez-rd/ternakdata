"""Brings the catalog server in line with PostgreSQL: who is in a project, and its grants.

Each project has two roles there. "All people" has what the grants give the built-in group;
the owners' role reads every catalog, for the project's owners and all platform admins. A
grant to one person or service account goes to their subjects. So a change of people touches
only the roles' members, and a change of grants only its object. The subjects of who leaves are
deleted there, with all they were given or own.

A grant names its object, and the catalog server knows objects by place. So each time a grant
is applied its object is looked up by name, and the grant remembers the place: access is taken
away there, also when the object has another name by then.

A change is saved before it is applied, with an AccessChange that says what to bring in line.
That goes once it is applied. While the catalog server is down or refuses it, it is tried again
(`keep_applying_changes`), and who loses access by it gets no new token (losses.py).

What runs create, rename and drop, nobody tells: `check_catalog` finds it, after each run
(after_runs.py).
"""

import logging
from collections.abc import Collection, Iterable, Sequence
from contextlib import suppress
from itertools import batched
from typing import NamedTuple
from uuid import UUID

import anyio
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import and_, delete, func, insert, not_, or_, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.errors import AppError
from control_plane.grants.models import AccessChange, CheckedObject, Grant
from control_plane.issuer.subjects import (
    ADMIN_PREFIX,
    Access,
    ProjectSubject,
    SubjectRole,
    admin_subject,
    all_people,
    owners,
    parse_subject,
    subjects_of,
)
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import (
    CatalogObjectNotFoundError,
    CatalogServer,
    CatalogServerError,
    CatalogServerUnreachableError,
    Namespace,
)
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User
from ternakdata_connectors.types import Identifier

logger = logging.getLogger(__name__)

# Serializes changes of people and grants (pg_advisory_xact_lock): each one writes to the
# catalog server what it reads here, so two at once could leave the older state there.
LOCK_ID = 0x7464_6772_616E  # "tdgran"

# What a namespace may be called that is created here, as in catalogs/schemas.py.
NEW_NAME: TypeAdapter[str] = TypeAdapter(Identifier)

# How often to look for changes that are not applied, in seconds; and while the catalog server
# fails them, at most this long between two tries.
INTERVAL = 1.0
MAX_WAIT = 5.0


class GrantedObject(NamedTuple):
    """What a grant is on, by name, and the place where it was applied last. A copy: it stays
    when the grant goes."""

    project_id: UUID
    catalog_id: UUID
    namespace: str | None = None
    table_name: str | None = None
    applied_to: str | None = None


def objects_of(grants: Iterable[Grant]) -> list[GrantedObject]:
    """What these grants are on, for a `commit_…`."""
    return [
        GrantedObject(g.project_id, g.catalog_id, g.namespace, g.table_name, g.applied_to)
        for g in grants
    ]


def grant_name(namespace: Namespace) -> str:
    """A namespace as grants name it."""
    return ".".join(namespace).lower()


def can_be_created(name: str) -> bool:
    """Whether a namespace of this name may be created here: its last level, the only one that
    is new."""
    try:
        NEW_NAME.validate_python(name.rpartition(".")[2])
    except ValidationError:
        return False
    return True


class AccessApplier:
    """Applies the changes of one database session to the catalog server.

    A change goes: `lock`, change the rows, then a `commit_…`. That commits, and then applies.
    It does not fail when the catalog server does: `waiting` says so, and the change is tried
    again later.
    """

    def __init__(
        self, session: AsyncSession, catalog_server: CatalogServer, *, login_enabled: bool
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.login_enabled = login_enabled
        # Whether a change that was committed here is not applied yet.
        self.waiting = False

    async def lock(self) -> None:
        """Waits for other changes, until this transaction ends. Read what the change depends
        on after it."""
        await self.session.execute(select(func.pg_advisory_xact_lock(LOCK_ID)))

    async def commit_members(
        self,
        *project_ids: UUID,
        losing: Collection[UUID] = (),
        leaving: User | None = None,
    ) -> None:
        """Commits a change of who is in these projects, or owns them. `losing`: who loses
        access by it. Nobody who was removed from Ternakdata: they get no token anyway.
        `leaving`: the person or service account that leaves all of them. Their grants went
        with their membership, and nothing of theirs stays on the catalog server."""
        await self._commit(*_member_changes(project_ids, losing, leaving))

    async def commit_platform_admins(
        self,
        *project_ids: UUID,
        losing: Collection[UUID] = (),
        leaving: User | None = None,
    ) -> None:
        """Commits a change of who is a platform admin: they read every project's catalogs, and
        may do everything on the catalog server, with a token of their own
        (catalog_server/router.py). `leaving`: who is one no longer. They keep only the projects
        they are a member of. If they were removed, `project_ids` are those they were in."""
        forget: list[str] = []
        if leaving is not None:
            await self.session.flush()
            joined = select(ProjectMember.project_id).where(ProjectMember.user_id == leaving.id)
            others = await self.session.scalars(
                select(Project.id)
                .where(Project.id.not_in(joined), Project.id.not_in(project_ids))
                .order_by(Project.id)
            )
            forget = [admin_subject(leaving.id)]
            forget += [subject for other in others for subject in _subjects_in(other, leaving)]
        await self._commit(
            AccessChange(losing=list(losing), forget=forget),
            *_member_changes(project_ids, leaving=leaving),
        )

    async def commit_grants(
        self,
        objects: Sequence[GrantedObject],
        *,
        losing: Collection[UUID | None] = (),
        losing_write: ProjectSubject | None = None,
        make_namespace: bool = False,
    ) -> None:
        """Commits a change of the grants on `objects`, all of one project. `losing`: who loses
        access by it; None for all people. `make_namespace`: write was given on a namespace
        that may not be there.

        `losing_write` is the writing subject of who may write less than before. What its runs
        created is theirs on the catalog server, and stays open to them without a grant. So it
        loses everything there, and gets back what its grants give, on other objects too: a run
        that uses one at that moment may be refused.
        """
        if not objects:
            await self.session.commit()
            return
        await self._commit(
            AccessChange(
                project_id=objects[0].project_id,
                objects=_saved(objects),
                make_namespace=make_namespace,
                forget=[] if losing_write is None else [str(losing_write)],
                losing=[user_id for user_id in losing if user_id is not None],
                all_people_lose=None in losing,
            )
        )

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
        if grants := waiting.all():
            for grant in grants:
                grant.applied = False
            await self.commit_grants(objects_of(grants))

    async def commit_dropped_namespace(self, catalog: Catalog, namespace: Namespace) -> None:
        """Deletes the grants on a namespace that was just dropped, and on all that was in
        it."""
        name = grant_name(namespace)
        inside = and_(
            Grant.catalog_id == catalog.id,
            or_(Grant.namespace == name, func.starts_with(Grant.namespace, f"{name}.")),
        )
        # A table may have moved to another namespace before: its access goes as well.
        grants = (await self.session.scalars(select(Grant).where(inside))).all()
        objects, losing = objects_of(grants), {grant.user_id for grant in grants}
        await self.session.execute(delete(Grant).where(inside))
        await self.commit_grants(objects, losing=losing)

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
            catalogs = await self._active_catalogs(project_id)
            grants = await self.session.scalars(select(Grant).where(Grant.project_id == project_id))
            # Every catalog: the owners' role reads those without a grant too.
            objects = [GrantedObject(project_id, catalog_id) for catalog_id in catalogs]
            granted = [o for o in objects_of(grants) if o.catalog_id in catalogs]
            await self._apply_objects([*objects, *granted], {})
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
        await self._apply_objects([GrantedObject(project_id, catalog_id)], {})

    async def apply_change(self, change_id: UUID) -> AppError | None:
        """Applies a saved change, if nobody did meanwhile, and commits. Returns why it could
        not: it stays then."""
        await self.lock()
        change = await self.session.get(AccessChange, change_id, populate_existing=True)
        if change is None:
            await self.session.commit()
            return None
        places: dict[str, GrantedObject] = {}
        try:
            # Its grants say that they are applied only if they are.
            async with self.session.begin_nested():
                await self._apply_change(change, places)
        except AppError as error:
            if not change.failed:
                logger.warning("A change of access is not applied yet: %s", error)
            change.failed = True
            # Where some of it may apply by now: the next try looks there too, also when the
            # objects have other names by then.
            found = [name._replace(applied_to=place) for place, name in places.items()]
            known = {o.applied_to for o in _objects_in(change)}
            new = _saved(o for o in found if o.applied_to not in known)
            change.objects = [*change.objects, *new]
            await self.session.commit()
            return error
        await self.session.delete(change)
        await self.session.commit()
        return None

    async def _apply_change(self, change: AccessChange, places: dict[str, GrantedObject]) -> None:
        """Adds to `places` where it gives and takes access, before it does."""
        # First: what follows gives back what they have now, as to who left and returned.
        for subject in change.forget:
            await self.catalog_server.forget_subject(subject)
        if change.project_id is None:
            await self._apply_operators()
        # One that is not there yet gets its roles when it is made (projects/service.py).
        projects = await self._active_projects(change.project_id)
        if change.members or change.project_id is None:
            for project_id in projects:
                await self.apply_members(project_id)
        objects = [*_objects_in(change), *await self._granted_to(change.forget)]
        # Another one gets its grants when it is made (catalogs/service.py), or is gone.
        catalogs = {
            catalog_id
            for project_id in {o.project_id for o in objects}.intersection(projects)
            for catalog_id in await self._active_catalogs(project_id)
        }
        objects = [o for o in objects if o.catalog_id in catalogs]
        if change.make_namespace:
            for on in objects:
                await self._make_namespace(on)
        await self._apply_objects(objects, places)

    async def _granted_to(self, subjects: Iterable[str]) -> list[GrantedObject]:
        """What the people and service accounts of these subjects have a grant on, each in the
        subject's project."""
        of_projects = [parse_subject(s) for s in subjects if not s.startswith(ADMIN_PREFIX)]
        if not of_projects:
            return []
        receivers = {(subject.project_id, subject.user_id) for subject in of_projects}
        grants = await self.session.scalars(
            select(Grant)
            .where(tuple_(Grant.project_id, Grant.user_id).in_(receivers))
            .order_by(Grant.id)
        )
        return objects_of(grants)

    async def _make_namespace(self, on: GrantedObject) -> None:
        """Makes the namespace, unless it is there or nobody may write it any more. Without its
        parent, or with a name that cannot be created, its grants wait for it."""
        if on.namespace is None or on.table_name is not None or not can_be_created(on.namespace):
            return
        writable = select(Grant.id).where(
            Grant.catalog_id == on.catalog_id,
            Grant.namespace == on.namespace,
            Grant.table_name.is_(None),
            Grant.access == Access.WRITE,
        )
        if await self.session.scalar(writable.limit(1)) is None:
            return
        levels = tuple(on.namespace.split("."))
        if await self.catalog_server.find_object(on.catalog_id, levels) is None:
            with suppress(CatalogObjectNotFoundError):
                await self.catalog_server.create_namespace(on.catalog_id, levels)

    async def _apply_objects(
        self, objects: Iterable[GrantedObject], places: dict[str, GrantedObject]
    ) -> None:
        """Gives everyone what they have on these objects now, and nothing else. Adds to
        `places` where that is, before it does."""
        objects = list(objects)
        places.update({o.applied_to: o for o in objects if o.applied_to is not None})
        for name in dict.fromkeys(o._replace(applied_to=None) for o in objects):
            for place in await self._find(name):
                places[place] = name
        for place, name in places.items():
            await self._apply_at(place, name)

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
        await self.session.execute(
            update(Grant).where(of_name).values(applied_to=place, applied=True)
        )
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

    async def _active_projects(self, project_id: UUID | None = None) -> list[UUID]:
        """The projects that the catalog server has: all, or this one if it does."""
        query = select(Project.id).where(Project.status == ProjectStatus.ACTIVE)
        if project_id is not None:
            query = query.where(Project.id == project_id)
        return list(await self.session.scalars(query.order_by(Project.id)))

    async def _active_catalogs(self, project_id: UUID) -> list[UUID]:
        """The project's catalogs that the catalog server has."""
        return list(
            await self.session.scalars(
                select(Catalog.id)
                .where(Catalog.project_id == project_id, Catalog.status == CatalogStatus.ACTIVE)
                .order_by(Catalog.id)
            )
        )

    async def _commit(self, *changes: AccessChange) -> None:
        self.session.add_all(changes)
        await self.session.commit()
        for change_id in [change.id for change in changes]:
            if await self.apply_change(change_id) is not None:
                self.waiting = True


def _member_changes(
    project_ids: Iterable[UUID],
    losing: Collection[UUID] = (),
    leaving: User | None = None,
) -> list[AccessChange]:
    return [
        AccessChange(
            project_id=project_id,
            members=True,
            losing=list(losing),
            forget=[] if leaving is None else _subjects_in(project_id, leaving),
        )
        for project_id in project_ids
    ]


def _subjects_in(project_id: UUID, user: User) -> list[str]:
    subjects = subjects_of(project_id, user.id, is_service_account=user.is_service_account)
    return [str(subject) for subject in subjects.values()]


def _saved(objects: Iterable[GrantedObject]) -> list[list[str | None]]:
    """The objects as an AccessChange holds them."""
    return [[str(o.catalog_id), o.namespace, o.table_name, o.applied_to] for o in objects]


def _objects_in(change: AccessChange) -> list[GrantedObject]:
    if change.project_id is None:
        return []
    return [
        GrantedObject(change.project_id, UUID(catalog_id), namespace, table, applied_to)
        for catalog_id, namespace, table, applied_to in change.objects
    ]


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


async def apply_changes(
    open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
) -> bool:
    """Tries every change that is not applied yet. Returns whether all of them are now: one
    that the catalog server refuses does not hold up the others."""
    async with open_db() as session:
        changes = (await session.scalars(select(AccessChange.id).order_by(AccessChange.id))).all()
    done = True
    for change_id in changes:
        try:
            async with open_db() as session:
                applier = AccessApplier(session, catalog_server, login_enabled=login_enabled)
                error = await applier.apply_change(change_id)
        except Exception:
            logger.exception("Access change %s could not be applied", change_id)
            done = False
            continue
        if error is None:
            logger.info("Access change %s is applied", change_id)
            continue
        done = False
        if isinstance(error, CatalogServerUnreachableError):
            break
    return done


async def keep_applying_changes(
    open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
) -> None:
    """Runs apply_changes for as long as the control plane runs; less often while it fails."""
    wait = INTERVAL
    while True:
        try:
            done = await apply_changes(open_db, catalog_server, login_enabled=login_enabled)
        except Exception:
            logger.exception("Could not look for access changes")
            done = False
        wait = INTERVAL if done else min(wait * 2, MAX_WAIT)
        await anyio.sleep(wait)
