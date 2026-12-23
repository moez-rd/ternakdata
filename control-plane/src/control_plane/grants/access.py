"""What a subject may do with the data of a project, answered from PostgreSQL: the project's
members and the grants. Everything that shows or opens data asks here.

A person has access as an owner or platform admin, or by a grant to them, to one of their groups
or to all people; a service account only by a grant to it or to one of its groups.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Exists, and_, exists, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant
from control_plane.groups.models import GroupMember
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import Namespace
from control_plane.users.models import User
from control_plane.volumes.models import Volume


def reader(principal: Principal, project_id: uuid.UUID) -> ProjectSubject:
    """The caller, as who reads the project's data."""
    return ProjectSubject(
        project_id,
        principal.user_id,
        Access.READ,
        is_service_account=principal.is_service_account,
    )


def reachable_by(
    subject: ProjectSubject, access: Access, namespace: str | InstrumentedAttribute[str]
) -> ColumnElement[bool]:
    """The condition on Catalog, for those of its project where `subject`'s user has `access` to
    all of `namespace`: a top-level one, by name or as the column that holds it.

    A grant gives it on the catalog or the namespace: one on a table or volume gives nothing
    else there. What a token may do is narrower still: one that only reads never writes
    (`subject.access`).
    """
    # Grants hold names in lowercase.
    return _reached(subject, access, or_(_ON_CATALOG, _on_namespace(func.lower(namespace))))


def volume_reachable_by(subject: ProjectSubject, access: Access) -> ColumnElement[bool]:
    """The condition on Volume, joined with its Catalog, for those of the subject's project
    whose files `subject`'s user has `access` to: by a grant on the volume, or on its namespace
    or catalog."""
    namespace = func.lower(Volume.namespace)
    on_it = or_(_ON_CATALOG, _on_namespace(namespace), Grant.volume_id == Volume.id)
    return _reached(subject, access, on_it)


def visible_to(subject: ProjectSubject) -> ColumnElement[bool]:
    """The condition on Catalog, for those of its project that `subject`'s user may read, or
    may read something in."""
    return _reached(subject, Access.READ, _HAS_OBJECT)


@dataclass(frozen=True)
class Reach:
    """What someone may read, or what they may write, of one catalog. Names are compared without
    case, as the catalog server does."""

    # All of the catalog.
    every: bool = False
    # The namespaces they reach all of, the tables and views, by namespace and name, and the
    # volumes with their namespaces. Names are in lowercase, as grants hold them.
    namespaces: frozenset[Namespace] = frozenset()
    tables: frozenset[tuple[Namespace, str]] = frozenset()
    volumes_in: frozenset[Namespace] = frozenset()
    volumes: frozenset[uuid.UUID] = frozenset()

    def covers(self, namespace: Namespace, table: str | None = None) -> bool:
        """Whether they reach the table or view, or without one all of the namespace; the empty
        one is the catalog."""
        levels = _lower(namespace)
        return (
            self.every
            or any(levels[:depth] in self.namespaces for depth in range(1, len(levels) + 1))
            or (table is not None and (levels, table.lower()) in self.tables)
        )

    def shows(self, namespace: Namespace) -> bool:
        """Whether they reach the namespace, or something in it at any depth."""
        levels = _lower(namespace)
        within = (*self.namespaces, *(holder for holder, _ in self.tables), *self.volumes_in)
        return self.covers(namespace) or any(name[: len(levels)] == levels for name in within)


async def reach_of(
    session: AsyncSession, subject: ProjectSubject, access: Access, catalog: Catalog
) -> Reach:
    """What `subject`'s user has `access` to in the catalog, one of the subject's project."""
    return (await reaches_of(session, subject, access, [catalog]))[catalog.id]


async def reaches_of(
    session: AsyncSession,
    subject: ProjectSubject,
    access: Access,
    catalogs: Iterable[Catalog],
    *,
    waiting: bool = False,
) -> dict[uuid.UUID, Reach]:
    """The same for each of these catalogs of the subject's project, by its id. With `waiting`,
    also what they will read once something has the name that a grant is on."""
    ids = [catalog.id for catalog in catalogs]
    if await session.scalar(select(_has_everything(subject))):
        return dict.fromkeys(ids, Reach(every=True))
    # Write on a name that nothing has may create it.
    if access is Access.WRITE:
        counts = Grant.access == Access.WRITE
    else:
        counts = true() if waiting else _HAS_OBJECT
    rows = await session.execute(
        select(
            Grant.catalog_id, Grant.namespace, Grant.table_name, Grant.volume_id, Volume.namespace
        )
        .outerjoin(Volume, Volume.id == Grant.volume_id)
        .where(Grant.catalog_id.in_(ids), _given_to(subject), counts)
    )
    grants = rows.all()

    def reach(id_: uuid.UUID) -> Reach:
        every = False
        namespaces: set[Namespace] = set()
        tables: set[tuple[Namespace, str]] = set()
        volumes_in: set[Namespace] = set()
        volumes: set[uuid.UUID] = set()
        for catalog_id, namespace, table, volume_id, volume_namespace in grants:
            if catalog_id != id_:
                continue
            if volume_id is not None:
                volumes.add(volume_id)
                volumes_in.add((volume_namespace.lower(),))
            elif namespace is None:
                every = True
            elif table is None:
                namespaces.add(tuple(namespace.split(".")))
            else:
                tables.add((tuple(namespace.split(".")), table))
        return Reach(
            every,
            frozenset(namespaces),
            frozenset(tables),
            frozenset(volumes_in),
            frozenset(volumes),
        )

    return {id_: reach(id_) for id_ in ids}


# What a grant is on. One on a volume has no namespace either.
_ON_CATALOG = and_(Grant.namespace.is_(None), Grant.volume_id.is_(None))
# A grant on a name that nothing has shows nothing. A catalog is there also before the catalog
# server has it, and a volume for as long as it has a grant.
_HAS_OBJECT = or_(Grant.namespace.is_(None), Grant.applied_to.is_not(None))


def _on_namespace(name: ColumnElement[str]) -> ColumnElement[bool]:
    return and_(Grant.namespace == name, Grant.table_name.is_(None))


def _reached(
    subject: ProjectSubject, access: Access, on: ColumnElement[bool]
) -> ColumnElement[bool]:
    """The condition on Catalog, for those of the subject's project that its user reaches: all
    of them, or by a grant that meets `on` and gives `access`."""
    # correlate_except(): nested in another EXISTS, it would else match a grant on any catalog.
    given = (
        exists()
        .where(Grant.catalog_id == Catalog.id, _given_to(subject), on)
        .correlate_except(Grant)
    )
    if access is Access.WRITE:
        given = given.where(Grant.access == Access.WRITE)
    return and_(Catalog.project_id == subject.project_id, or_(_has_everything(subject), given))


def _has_everything(subject: ProjectSubject) -> ColumnElement[bool]:
    """Whether the subject's user reads and writes every catalog of the project without a
    grant."""
    if subject.user_id is None:
        # The local user, while there is no login.
        return true()
    if subject.is_service_account:
        return false()
    platform_admin = exists().where(User.id == subject.user_id, User.is_platform_admin)
    owner = _member(subject).where(ProjectMember.role == ProjectRole.OWNER)
    return or_(platform_admin, owner)


def _given_to(subject: ProjectSubject) -> ColumnElement[bool]:
    """The condition on Grant, for those that the subject's user has."""
    groups = select(GroupMember.group_id).where(
        GroupMember.project_id == subject.project_id, GroupMember.user_id == subject.user_id
    )
    to_them = or_(Grant.user_id == subject.user_id, Grant.group_id.in_(groups))
    if subject.is_service_account:
        return to_them
    return or_(to_them, and_(Grant.all_people, _member(subject)))


def _member(subject: ProjectSubject) -> Exists:
    return exists().where(
        ProjectMember.project_id == subject.project_id,
        ProjectMember.user_id == subject.user_id,
    )


def _lower(namespace: Namespace) -> Namespace:
    return tuple(level.lower() for level in namespace)
