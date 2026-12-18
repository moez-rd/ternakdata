"""The machine identities the issuer signs for, and where their tokens go.

Subjects are stable, never one per run: Lakekeeper makes a user for each subject it sees.
"""

from enum import StrEnum
from uuid import UUID

# The control plane itself: management calls and query sessions.
CONTROL_PLANE = "ternakdata"
# The `aud` of tokens for the catalog server (LAKEKEEPER__OPENID_AUDIENCE).
CATALOG_SERVER_AUDIENCE = "lakekeeper"


class Access(StrEnum):
    READER = "reader"
    WRITER = "writer"


def catalog_subject(catalog_id: UUID, access: Access) -> str:
    """Who reads, or writes, one catalog: what runs and query sessions sign in to the
    catalog server as."""
    return f"catalog:{catalog_id}:{access}"


def parse_catalog_subject(subject: str) -> tuple[UUID, Access]:
    """The catalog and access of a `catalog_subject`. ValueError for any other subject."""
    kind, _, rest = subject.partition(":")
    catalog_id, _, access = rest.partition(":")
    if kind != "catalog":
        raise ValueError(f"Not a catalog subject: {subject}")
    return UUID(catalog_id), Access(access)


# Platform admins, who may do everything on the catalog server while they are admins.
ADMIN_PREFIX = "user:"


def admin_subject(user_id: UUID) -> str:
    """A platform admin, debugging the catalog server with a token of their own."""
    return f"{ADMIN_PREFIX}{user_id}"
