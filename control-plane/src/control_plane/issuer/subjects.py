"""The machine identities the issuer signs for, and where their tokens go.

Subjects are stable, never one per run or query: Lakekeeper makes a user for each subject it
sees. They hold ids, so names can change.
"""

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

# The control plane itself: management calls and browsing catalogs.
CONTROL_PLANE = "ternakdata"
# The `aud` of tokens for the catalog server (LAKEKEEPER__OPENID_AUDIENCE).
CATALOG_SERVER_AUDIENCE = "lakekeeper"


class Access(StrEnum):
    READ = "read"
    # Reads too.
    WRITE = "write"


# In place of a user id: everyone, while authentication is off.
LOCAL_USER = "local"


@dataclass(frozen=True)
class ProjectSubject:
    """A person or a service account in one project: what queries and runs sign in to the
    catalog server as."""

    project_id: UUID
    # None: the local user, while authentication is off.
    user_id: UUID | None
    access: Access
    is_service_account: bool = False

    def __str__(self) -> str:
        kind = "sa" if self.is_service_account else "user"
        return f"{subject_prefix(self.project_id)}{kind}:{self.user_id or LOCAL_USER}:{self.access}"


def subjects_of(
    project_id: UUID, user_id: UUID, *, is_service_account: bool
) -> dict[Access, ProjectSubject]:
    """The two subjects of a person or a service account: queries sign in as the one that
    reads, runs as the one that writes."""
    return {
        access: ProjectSubject(project_id, user_id, access, is_service_account=is_service_account)
        for access in Access
    }


def subject_prefix(project_id: UUID) -> str:
    """What every subject of the project starts with, and no other."""
    return f"project:{project_id}:"


def parse_subject(subject: str) -> ProjectSubject:
    """The subject of a project written as `subject`. ValueError for any other."""
    match subject.split(":"):
        case ["project", project_id, "user", user_id, access]:
            person = None if user_id == LOCAL_USER else UUID(user_id)
            return ProjectSubject(UUID(project_id), person, Access(access))
        case ["project", project_id, "sa", account_id, access]:
            return ProjectSubject(
                UUID(project_id), UUID(account_id), Access(access), is_service_account=True
            )
    raise ValueError(f"Not a subject of a project: {subject}")


@dataclass(frozen=True)
class SubjectRole:
    """A set of subjects of one project. What the catalog server gives it, all of them have,
    so a change of who is in it touches no catalog."""

    project_id: UUID
    # Unique in the project, and the same for good: the catalog server's role carries it.
    name: str

    def __str__(self) -> str:
        return self.name


def all_people(project_id: UUID) -> SubjectRole:
    """The built-in group "All people": every person of the project, reading."""
    return SubjectRole(project_id, "all-people:read")


def group_roles(project_id: UUID, group_id: UUID) -> dict[Access, SubjectRole]:
    """The two roles of a group that owners made. The one that reads holds every subject of its
    members, the one that writes only those that write: so nobody's queries write."""
    return {access: SubjectRole(project_id, f"group:{group_id}:{access}") for access in Access}


def owners(project_id: UUID) -> SubjectRole:
    """Who reads every catalog of the project without a grant. Shown nowhere."""
    return SubjectRole(project_id, "owners:read")


# Platform admins, who may do everything on the catalog server while they are admins.
ADMIN_PREFIX = "user:"


def admin_subject(user_id: UUID) -> str:
    """A platform admin, debugging the catalog server with a token of their own."""
    return f"{ADMIN_PREFIX}{user_id}"
