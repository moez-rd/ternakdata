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


# How a CatalogSubject spells its access.
_ROLES = {Access.READ: "reader", Access.WRITE: "writer"}
_ROLE_ACCESS = {role: access for access, role in _ROLES.items()}


@dataclass(frozen=True)
class CatalogSubject:
    """Who may read, or write, one catalog. Has its grants (catalogs/service.py), but nothing
    signs in as it."""

    catalog_id: UUID
    access: Access

    def __str__(self) -> str:
        return f"catalog:{self.catalog_id}:{_ROLES[self.access]}"


# In place of a user id: everyone, while authentication is off.
LOCAL_USER = "local"


@dataclass(frozen=True)
class ProjectSubject:
    """A person or a service account in one project: what queries and runs sign in to the
    catalog server as. Reaches every active catalog of the project."""

    project_id: UUID
    # None: the local user, while authentication is off.
    user_id: UUID | None
    access: Access
    is_service_account: bool = False

    def __str__(self) -> str:
        kind = "sa" if self.is_service_account else "user"
        return f"project:{self.project_id}:{kind}:{self.user_id or LOCAL_USER}:{self.access}"


def parse_subject(subject: str) -> CatalogSubject | ProjectSubject:
    """The subject written as `subject`. ValueError for one that is neither of the two."""
    match subject.split(":"):
        case ["catalog", catalog_id, role] if role in _ROLE_ACCESS:
            return CatalogSubject(UUID(catalog_id), _ROLE_ACCESS[role])
        case ["project", project_id, "user", user_id, access]:
            person = None if user_id == LOCAL_USER else UUID(user_id)
            return ProjectSubject(UUID(project_id), person, Access(access))
        case ["project", project_id, "sa", account_id, access]:
            return ProjectSubject(
                UUID(project_id), UUID(account_id), Access(access), is_service_account=True
            )
    raise ValueError(f"Not a subject of a catalog or a project: {subject}")


# Platform admins, who may do everything on the catalog server while they are admins.
ADMIN_PREFIX = "user:"


def admin_subject(user_id: UUID) -> str:
    """A platform admin, debugging the catalog server with a token of their own."""
    return f"{ADMIN_PREFIX}{user_id}"
