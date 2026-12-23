"""What a subject may do with the data of a catalog, answered from PostgreSQL: the project's
members and the grants."""

from sqlalchemy import ColumnElement, and_, exists, or_

from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant, ReceiverKind
from control_plane.issuer.subjects import ProjectSubject
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.users.models import User


def readable_by(subject: ProjectSubject) -> ColumnElement[bool]:
    """The condition on Catalog for those `subject` may read, all of its project."""
    in_project = Catalog.project_id == subject.project_id
    if subject.is_service_account or subject.user_id is None:
        # Not by grants yet: a service account reaches every catalog of its project. Nor ever:
        # the local user, while there is no login.
        return in_project
    platform_admin = exists().where(User.id == subject.user_id, User.is_platform_admin)
    member = exists().where(
        ProjectMember.project_id == subject.project_id,
        ProjectMember.user_id == subject.user_id,
    )
    owner = member.where(ProjectMember.role == ProjectRole.OWNER)
    # correlate(): nested in another EXISTS, it would else match a grant on any catalog.
    given_to_all_people = (
        exists()
        .where(Grant.catalog_id == Catalog.id, Grant.receiver == ReceiverKind.ALL_PEOPLE)
        .correlate(Catalog)
    )
    return and_(in_project, or_(platform_admin, owner, and_(member, given_to_all_people)))
