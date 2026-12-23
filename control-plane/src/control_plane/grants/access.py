"""What a subject may do with the data of a project, answered from PostgreSQL: the project's
members and the grants. Everything that shows or opens data asks here.

A person has access as an owner or platform admin, or by a grant to them or to all people; a
service account only by a grant to it.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, Exists, and_, exists, false, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import Namespace
from control_plane.users.models import User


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

    A grant gives it on the catalog or the namespace: one on a table gives nothing else there.
    What a token may do is narrower still: one that only reads never writes (`subject.access`).
    """
    on_all_of_it = and_(
        Grant.table_name.is_(None),
        # Grants hold names in lowercase.
        or_(Grant.namespace.is_(None), Grant.namespace == func.lower(namespace)),
    )
    if access is Access.WRITE:
        on_all_of_it = and_(on_all_of_it, Grant.access == Access.WRITE)
    return _reached(subject, on_all_of_it)


def visible_to(subject: ProjectSubject) -> ColumnElement[bool]:
    """The condition on Catalog, for those of its project that `subject`'s user may read, or
    may read something in."""
    return _reached(subject, _HAS_OBJECT)


@dataclass(frozen=True)
class Readable:
    """What someone may read of one catalog. Names are compared without case, as the catalog
    server does."""

    # All of the catalog.
    every: bool = False
    # The namespaces they may read all of, and the tables and views, by namespace and name. In
    # lowercase, as grants hold them.
    namespaces: frozenset[Namespace] = frozenset()
    tables: frozenset[tuple[Namespace, str]] = frozenset()

    def covers(self, namespace: Namespace, table: str | None = None) -> bool:
        """Whether they may read the table or view, or without one all of the namespace."""
        levels = _lower(namespace)
        return (
            self.every
            or any(levels[:depth] in self.namespaces for depth in range(1, len(levels) + 1))
            or (table is not None and (levels, table.lower()) in self.tables)
        )

    def shows(self, namespace: Namespace) -> bool:
        """Whether they may read the namespace, or something in it at any depth."""
        levels = _lower(namespace)
        within = (*self.namespaces, *(holder for holder, _ in self.tables))
        return self.covers(namespace) or any(name[: len(levels)] == levels for name in within)


async def readable(session: AsyncSession, subject: ProjectSubject, catalog: Catalog) -> Readable:
    """What `subject`'s user may read of the catalog, one of the subject's project."""
    if await session.scalar(select(_reads_everything(subject))):
        return Readable(every=True)
    grants = (
        await session.execute(
            select(Grant.namespace, Grant.table_name).where(
                Grant.catalog_id == catalog.id, _given_to(subject), _HAS_OBJECT
            )
        )
    ).all()
    return Readable(
        every=any(namespace is None for namespace, _ in grants),
        namespaces=frozenset(
            tuple(namespace.split("."))
            for namespace, table in grants
            if namespace is not None and table is None
        ),
        tables=frozenset(
            (tuple(namespace.split(".")), table)
            for namespace, table in grants
            if namespace is not None and table is not None
        ),
    )


# A grant on a name that nothing has shows nothing. A catalog is there also before the catalog
# server has it.
_HAS_OBJECT = or_(Grant.namespace.is_(None), Grant.applied_to.is_not(None))


def _reached(subject: ProjectSubject, on: ColumnElement[bool]) -> ColumnElement[bool]:
    """The condition on Catalog, for those of the subject's project that its user reaches: all
    of them, or by a grant that meets `on`."""
    # correlate_except(): nested in another EXISTS, it would else match a grant on any catalog.
    given = (
        exists()
        .where(Grant.catalog_id == Catalog.id, _given_to(subject), on)
        .correlate_except(Grant)
    )
    return and_(Catalog.project_id == subject.project_id, or_(_reads_everything(subject), given))


def _reads_everything(subject: ProjectSubject) -> ColumnElement[bool]:
    """Whether the subject's user reaches every catalog of the project without a grant."""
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
    to_user = Grant.user_id == subject.user_id
    if subject.is_service_account:
        return to_user
    return or_(to_user, and_(Grant.all_people, _member(subject)))


def _member(subject: ProjectSubject) -> Exists:
    return exists().where(
        ProjectMember.project_id == subject.project_id,
        ProjectMember.user_id == subject.user_id,
    )


def _lower(namespace: Namespace) -> Namespace:
    return tuple(level.lower() for level in namespace)
