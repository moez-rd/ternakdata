"""What a subject may do with the data of a namespace, answered from PostgreSQL: the project's
members and the grants."""

from sqlalchemy import ColumnElement, and_, exists, func, or_
from sqlalchemy.orm import InstrumentedAttribute

from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.users.models import User


def reachable_by(
    subject: ProjectSubject, access: Access, namespace: str | InstrumentedAttribute[str]
) -> ColumnElement[bool]:
    """The condition on Catalog, for those of its project where `subject`'s user has `access` to
    all of `namespace`: a top-level one, by name or as the column that holds it.

    A person has it as an owner or platform admin, or by a grant to them or to all people; a
    service account only by a grant to it. The grant is on the catalog or the namespace: one on
    a table gives nothing else there. What a token may do is narrower still: one that only
    reads never writes (`subject.access`).
    """
    in_project = Catalog.project_id == subject.project_id
    if subject.user_id is None:
        # The local user, while there is no login.
        return in_project
    # correlate_except(): nested in another EXISTS, it would else match a grant on any catalog.
    given = (
        exists()
        .where(
            Grant.catalog_id == Catalog.id,
            Grant.table_name.is_(None),
            # Grants hold names in lowercase.
            or_(Grant.namespace.is_(None), Grant.namespace == func.lower(namespace)),
        )
        .correlate_except(Grant)
    )
    if access is Access.WRITE:
        given = given.where(Grant.access == Access.WRITE)
    given_to_user = given.where(Grant.user_id == subject.user_id)
    if subject.is_service_account:
        return and_(in_project, given_to_user)
    platform_admin = exists().where(User.id == subject.user_id, User.is_platform_admin)
    member = exists().where(
        ProjectMember.project_id == subject.project_id,
        ProjectMember.user_id == subject.user_id,
    )
    owner = member.where(ProjectMember.role == ProjectRole.OWNER)
    given_to_all_people = and_(member, given.where(Grant.all_people))
    return and_(in_project, or_(platform_admin, owner, given_to_user, given_to_all_people))
