"""Brings the catalog server in line with PostgreSQL: who is in a project, and its grants.

Each project has two roles there. "All people" has what the grants give the built-in group;
the owners' role reads every catalog, for the project's owners and all platform admins. Each
group that owners made has two more, one that reads and one that writes, which carry its id. A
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
(after_runs.py). And what anyone changes on the catalog server itself, a check of everything
finds, at every start and every hour (full_check.py).
"""

import logging
import time
from collections.abc import AsyncGenerator, Collection, Iterable, Mapping, Sequence, Set
from contextlib import suppress
from itertools import batched
from typing import Any, NamedTuple
from uuid import UUID

import anyio
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import and_, delete, func, not_, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.errors import AppError
from control_plane.grants.models import AccessChange, CheckedObject, Grant
from control_plane.groups.models import Group, GroupMember
from control_plane.issuer.subjects import (
    ADMIN_PREFIX,
    Access,
    ProjectSubject,
    SubjectRole,
    admin_subject,
    all_people,
    group_roles,
    owners,
    parse_subject,
    subjects_of,
)
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import (
    AccessFix,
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

# How many namespaces, tables and views to check before changes of access get their turn.
# Lakekeeper takes 20 to 50 ms for each.
BATCH = 10


class GrantedObject(NamedTuple):
    """What a grant is on, by name, and the place where it was applied last. A copy: it stays
    when the grant goes."""

    project_id: UUID
    catalog_id: UUID
    namespace: str | None = None
    table_name: str | None = None
    applied_to: str | None = None


class Loss(NamedTuple):
    """Who loses access by a change of grants or of a group's members."""

    users: frozenset[UUID] = frozenset()
    # Whoever is in one of these until the change is applied loses too.
    groups: frozenset[UUID] = frozenset()
    all_people: bool = False
    # The writing subjects of who may write less than before. What their runs created is theirs
    # on the catalog server, and stays open to them without a grant. So they lose everything
    # there, and get back what their grants give, on other objects too: a run that uses one at
    # that moment may be refused.
    writing: frozenset[str] = frozenset()


NO_LOSS = Loss()


class CheckedBatch(NamedTuple):
    """What `check_catalog` did under one lock."""

    # Namespaces, tables and views.
    objects: int
    # On what was new, or under another name: runs do that as well, so it says nothing is wrong.
    fixes: list[tuple[GrantedObject, AccessFix]]
    # On the rest.
    repairs: list[tuple[GrantedObject, AccessFix]]
    # Whether the catalog server refused an object, which is left for the next check.
    failed: bool
    # How long it took, without the wait for the lock.
    seconds: float


def objects_of(grants: Iterable[Grant]) -> list[GrantedObject]:
    """What these grants are on, for a `commit_…`. Not volumes, which the catalog server does
    not know."""
    return [
        GrantedObject(g.project_id, g.catalog_id, g.namespace, g.table_name, g.applied_to)
        for g in grants
        if g.volume_id is None
    ]


def loss_by_leaving(group: Group, members: Iterable[User], grants: Iterable[Grant]) -> Loss:
    """What it means for these members to leave their group, which has these grants."""
    members = list(members)
    return Loss(
        users=frozenset(user.id for user in members),
        writing=_writing(group.project_id, members) if _any_writes(grants) else frozenset(),
    )


def _any_writes(grants: Iterable[Grant]) -> bool:
    return any(g.access is Access.WRITE and g.volume_id is None for g in grants)


def _writing(project_id: UUID, users: Iterable[User]) -> frozenset[str]:
    return frozenset(
        str(subjects_of(project_id, u.id, is_service_account=u.is_service_account)[Access.WRITE])
        for u in users
    )


def grant_name(namespace: Namespace) -> str:
    """A namespace as grants name it."""
    return ".".join(namespace).lower()


def describe(on: GrantedObject) -> str:
    """The object as the log names it."""
    name = ".".join(part for part in (on.namespace, on.table_name) if part)
    return f"catalog {on.catalog_id}" + (f", {name}" if name else "")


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
        loss: Loss = NO_LOSS,
        make_namespace: bool = False,
    ) -> None:
        """Commits a change of the grants on `objects`, all of one project. `make_namespace`:
        write was given on a namespace that may not be there."""
        if not objects:
            await self.session.commit()
            return
        await self._commit(
            AccessChange(
                project_id=objects[0].project_id,
                objects=_saved(objects),
                make_namespace=make_namespace,
                **_lost(loss),
            )
        )

    async def commit_group(
        self,
        project_id: UUID,
        group_id: UUID,
        *,
        objects: Iterable[GrantedObject] = (),
        loss: Loss = NO_LOSS,
    ) -> None:
        """Commits a change of who is in the group, or that it is deleted: `objects` is then
        what it had grants on."""
        await self._commit(
            AccessChange(
                project_id=project_id, groups=[group_id], objects=_saved(objects), **_lost(loss)
            )
        )

    async def loss_of(self, grants: Iterable[Grant]) -> Loss:
        """What it means for their receivers to lose these grants, or to write by them no more.
        Nothing for those on volumes: they need no catalog server."""
        loss = NO_LOSS
        for grant in grants:
            if grant.volume_id is not None:
                continue
            users: list[User] = []
            if grant.user is not None:
                users = [grant.user]
            elif grant.group_id is not None:
                users = await self.group_members(grant.group_id)
            writing = _writing(grant.project_id, users) if _any_writes([grant]) else frozenset()
            loss = Loss(
                loss.users | {user.id for user in users},
                loss.groups | ({grant.group_id} if grant.group_id else set()),
                loss.all_people or grant.all_people,
                loss.writing | writing,
            )
        return loss

    async def group_members(self, group_id: UUID) -> list[User]:
        members = await self.session.scalars(
            select(User)
            .join(GroupMember, GroupMember.user_id == User.id)
            .where(GroupMember.group_id == group_id)
            .order_by(User.id)
        )
        return list(members)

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
        objects, loss = objects_of(grants), await self.loss_of(grants)
        await self.session.execute(delete(Grant).where(inside))
        # Nothing is left in it that anyone could own.
        await self.commit_grants(objects, loss=loss._replace(writing=frozenset()))

    async def check_catalog(
        self, project_id: UUID, catalog_id: UUID, *, everything: bool = False
    ) -> AsyncGenerator[CheckedBatch]:
        """Puts right what changed in the catalog without us, as runs do. Whoever created a
        namespace, table or view has no more access to it than the grants give, and each grant
        works on what has its name now. Looks only at what is new since the last check, and at
        what has another name; with `everything` at the rest too.

        Locks and commits for a few objects at a time, and yields after that: other changes get
        their turn, and what is done stays done if the check stops. One object that the catalog
        server refuses is left for the next check. Another check may go on meanwhile."""
        of_catalog = CheckedObject.catalog_id == catalog_id
        # Before the listing: what another check adds since is then not taken for gone.
        checked = set(await self.session.scalars(select(CheckedObject.place).where(of_catalog)))
        await self.session.commit()
        found: dict[str, tuple[Namespace, str | None]] = {}
        refused: AppError | None = None
        try:
            # Without the lock: it takes seconds for thousands of tables.
            found = await self.catalog_server.list_objects(catalog_id)
        except (CatalogServerError, CatalogObjectNotFoundError) as error:
            refused = error
        await self.lock()
        if catalog_id not in await self.active_catalogs(project_id):
            await self.session.commit()
            return
        if refused is not None:
            raise refused
        names = {
            place: GrantedObject(
                project_id, catalog_id, grant_name(namespace), table and table.lower()
            )
            for place, (namespace, table) in found.items()
        }
        places = {name: place for place, name in names.items()}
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
        for gone in batched(checked - names.keys(), 1000, strict=False):
            await self.session.execute(
                delete(CheckedObject).where(of_catalog, CheckedObject.place.in_(gone))
            )
        await self.session.commit()

        # First what is open to those of its old name.
        of_moved = {places.get(name) for name in moved}
        others = [(place, name) for place, name in names.items() if place not in of_moved]
        to_check: list[tuple[str | None, GrantedObject]] = [
            *((None, name) for name in moved),
            *((place, name) for place, name in others if place not in checked),
        ]
        if everything:
            to_check += [(place, name) for place, name in others if place in checked]
        for batch in batched(to_check, BATCH, strict=False):
            await self.lock()
            if catalog_id not in await self.active_catalogs(project_id):
                await self.session.commit()
                return
            done = await self._check_batch(catalog_id, batch, places, checked)
            await self.session.commit()
            yield done

    async def _check_batch(
        self,
        catalog_id: UUID,
        batch: Sequence[tuple[str | None, GrantedObject]],
        places: Mapping[GrantedObject, str],
        checked: Set[str],
    ) -> CheckedBatch:
        """Checks these objects: each by its place, or by its name if that has moved, which is
        looked up again. `places` and `checked` are of when the check began."""
        started = time.monotonic()
        new = {place for place, _ in batch if place is not None} - checked
        done_since = set(
            await self.session.scalars(
                select(CheckedObject.place).where(
                    CheckedObject.catalog_id == catalog_id, CheckedObject.place.in_(new)
                )
            )
        )
        fixes: list[tuple[GrantedObject, AccessFix]] = []
        repairs: list[tuple[GrantedObject, AccessFix]] = []
        done: set[str] = set()
        failed = False
        for place, name in batch:
            if place in done_since:
                continue
            applied: dict[str, GrantedObject] = {}
            try:
                if place is None:
                    async with self.session.begin_nested():
                        fixes += await self._apply_objects([name], applied)
                else:
                    applied[place] = name
                    changed = repairs if place in checked else fixes
                    changed += [(name, fix) for fix in await self.apply_at(place, name)]
            except CatalogServerUnreachableError:
                raise
            except CatalogServerError as error:
                logger.warning("Access to %s could not be checked: %s", describe(name), error)
                failed = True
                continue
            done |= applied.keys()
        # Not what a grant was applied to before, if that is gone.
        if done := done.intersection(places.values()):
            await self.session.execute(
                insert(CheckedObject)
                .values([{"catalog_id": catalog_id, "place": place} for place in done])
                .on_conflict_do_nothing()
            )
        return CheckedBatch(
            objects=sum(name in places for _, name in batch),
            fixes=fixes,
            repairs=repairs,
            failed=failed,
            seconds=time.monotonic() - started,
        )

    async def apply_members(self, project_id: UUID) -> None:
        """Puts everyone in the project's roles who belongs there now, and nobody else."""
        for role, members in (await self.role_members(project_id)).items():
            await self.catalog_server.set_role_members(role, members)

    async def role_members(self, project_id: UUID) -> dict[SubjectRole, set[ProjectSubject]]:
        """The project's roles, those of its groups too, and who belongs in them now."""
        groups = await self.session.scalars(select(Group.id).where(Group.project_id == project_id))
        roles = await self._people_roles(project_id)
        for group_id in groups.all():
            roles |= await self._group_roles(project_id, group_id)
        return roles

    async def _group_roles(
        self, project_id: UUID, group_id: UUID
    ) -> dict[SubjectRole, set[ProjectSubject]]:
        roles = group_roles(project_id, group_id)
        members: dict[SubjectRole, set[ProjectSubject]] = {role: set() for role in roles.values()}
        for user in await self.group_members(group_id):
            subjects = subjects_of(project_id, user.id, is_service_account=user.is_service_account)
            members[roles[Access.READ]] |= set(subjects.values())
            members[roles[Access.WRITE]].add(subjects[Access.WRITE])
        return members

    async def _apply_group(self, project_id: UUID, group_id: UUID) -> None:
        """Puts in the group's roles who is in it now, and nobody else. If it was deleted, they
        go too."""
        if await self.session.scalar(select(Group.id).where(Group.id == group_id)) is None:
            for role in group_roles(project_id, group_id).values():
                await self.catalog_server.delete_role(role)
            return
        for role, members in (await self._group_roles(project_id, group_id)).items():
            await self.catalog_server.set_role_members(role, members)

    async def _people_roles(self, project_id: UUID) -> dict[SubjectRole, set[ProjectSubject]]:
        """The roles of all people and of the owners."""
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

        return {
            all_people(project_id): readers({*people}),
            owners(project_id): readers(reading_all),
        }

    async def apply_catalog(
        self, project_id: UUID, catalog_id: UUID
    ) -> list[tuple[GrantedObject, AccessFix]]:
        """Gives everyone what they have on the catalog now, and nothing else."""
        return await self._apply_objects([GrantedObject(project_id, catalog_id)], {})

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
            await self.apply_operators()
        # One that is not there yet gets its roles when it is made (projects/service.py).
        projects = await self.active_projects(change.project_id)
        if change.members or change.project_id is None:
            for project_id in projects:
                for role, members in (await self._people_roles(project_id)).items():
                    await self.catalog_server.set_role_members(role, members)
        groups = await self._groups_of(change.forget)
        if change.project_id is not None:
            groups |= {(change.project_id, group_id) for group_id in change.groups}
        for project_id, group_id in sorted(groups):
            if project_id in projects:
                await self._apply_group(project_id, group_id)
        objects = [*_objects_in(change), *await self._granted_to(change.forget)]
        # Another one gets its grants when it is made (catalogs/service.py), or is gone.
        catalogs = {
            catalog_id
            for project_id in {o.project_id for o in objects}.intersection(projects)
            for catalog_id in await self.active_catalogs(project_id)
        }
        objects = [o for o in objects if o.catalog_id in catalogs]
        if change.make_namespace:
            for on in objects:
                await self._make_namespace(on)
        await self._apply_objects(objects, places)

    async def _granted_to(self, subjects: Iterable[str]) -> list[GrantedObject]:
        """What the people and service accounts of these subjects have a grant of their own on,
        each in the subject's project."""
        receivers = _users_of(subjects)
        if not receivers:
            return []
        grants = await self.session.scalars(
            select(Grant)
            .where(tuple_(Grant.project_id, Grant.user_id).in_(receivers))
            .order_by(Grant.id)
        )
        return objects_of(grants)

    async def _groups_of(self, subjects: Iterable[str]) -> set[tuple[UUID, UUID]]:
        """The groups they are in, each as its project's id and its own."""
        members = _users_of(subjects)
        if not members:
            return set()
        rows = await self.session.execute(
            select(GroupMember.project_id, GroupMember.group_id).where(
                tuple_(GroupMember.project_id, GroupMember.user_id).in_(members)
            )
        )
        return {(project_id, group_id) for project_id, group_id in rows}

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
    ) -> list[tuple[GrantedObject, AccessFix]]:
        """Gives everyone what they have on these objects now, and nothing else. Adds to
        `places` where that is, before it does."""
        objects = list(objects)
        places.update({o.applied_to: o for o in objects if o.applied_to is not None})
        for name in dict.fromkeys(o._replace(applied_to=None) for o in objects):
            for place in await self._find(name):
                places[place] = name
        return [(on, fix) for place, on in places.items() for fix in await self.apply_at(place, on)]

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
            Grant.volume_id.is_(None),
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

    async def apply_at(self, place: str, name: GrantedObject) -> list[AccessFix]:
        """Gives everyone what the grants applied to this place give them, and nothing else."""
        project_id = name.project_id
        access: dict[ProjectSubject | SubjectRole, Access] = {}
        if name.namespace is None:
            access[owners(project_id)] = Access.READ
        rows = await self.session.execute(
            select(Grant.access, Grant.user_id, Grant.group_id, User.email)
            .outerjoin(User, User.id == Grant.user_id)
            .where(Grant.applied_to == place)
        )
        for given, user_id, group_id, email in rows:
            if group_id is not None:
                roles = group_roles(project_id, group_id)
                access[roles[Access.READ]] = Access.READ
                if given is Access.WRITE:
                    access[roles[Access.WRITE]] = given
                continue
            if user_id is None:
                access[all_people(project_id)] = given
                continue
            is_account = email is None
            subjects = subjects_of(project_id, user_id, is_service_account=is_account)
            access[subjects[Access.READ]] = Access.READ
            # Runs sign in as this one, also those of an account that may only read.
            if is_account or given is Access.WRITE:
                access[subjects[Access.WRITE]] = given
        return await self.catalog_server.set_access(place, access)

    async def known_subjects(self) -> set[str]:
        """Everyone who may have access to anything on the catalog server, but for the control
        plane."""
        members = await self.session.execute(
            select(ProjectMember.project_id, User).join(User, User.id == ProjectMember.user_id)
        )
        known = {s for project_id, user in members for s in _subjects_in(project_id, user)}
        projects = (await self.session.scalars(select(Project.id))).all()
        admins = await self.session.scalars(select(User).where(User.is_platform_admin))
        for admin in admins:
            known.add(admin_subject(admin.id))
            known.update(s for project_id in projects for s in _subjects_in(project_id, admin))
        if not self.login_enabled:
            known |= {
                str(ProjectSubject(project_id, None, access))
                for project_id in projects
                for access in Access
            }
        return known

    async def apply_operators(self) -> list[AccessFix]:
        """Makes exactly the platform admins operators, beside the control plane."""
        admins = await self.session.scalars(select(User.id).where(User.is_platform_admin))
        return await self.catalog_server.set_operators({admin_subject(a) for a in admins})

    async def active_projects(self, project_id: UUID | None = None) -> list[UUID]:
        """The projects that the catalog server has: all, or this one if it does."""
        query = select(Project.id).where(Project.status == ProjectStatus.ACTIVE)
        if project_id is not None:
            query = query.where(Project.id == project_id)
        return list(await self.session.scalars(query.order_by(Project.id)))

    async def active_catalogs(self, project_id: UUID) -> list[UUID]:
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


def _lost(loss: Loss) -> dict[str, Any]:
    """The loss as an AccessChange holds it."""
    return {
        "forget": sorted(loss.writing),
        "losing": sorted(loss.users),
        "groups_lose": sorted(loss.groups),
        "all_people_lose": loss.all_people,
    }


def _users_of(subjects: Iterable[str]) -> set[tuple[UUID, UUID | None]]:
    """Whose these subjects are, each as the project's id and the user's. Not those that platform
    admins have outside of projects."""
    of_projects = [parse_subject(s) for s in subjects if not s.startswith(ADMIN_PREFIX)]
    return {(subject.project_id, subject.user_id) for subject in of_projects}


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
