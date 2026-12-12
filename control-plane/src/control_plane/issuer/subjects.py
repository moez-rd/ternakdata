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
    """Who reads, or writes, one catalog: what runs sign in to the catalog server as."""
    return f"catalog:{catalog_id}:{access}"
