import uuid
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Identity:
    """Who the IdP says someone is, read from the claims of a token it signed.

    Says nothing about access: an identity becomes a Principal only once it matches a
    registered user (see users.admission).
    """

    issuer: str
    subject: str  # the IdP's stable id for this identity (`sub`)
    username: str
    display_name: str
    email: str | None
    email_verified: bool
    groups: tuple[str, ...]


@dataclass(frozen=True)
class Principal:
    """Who is calling, as a registered user: a person, or an agent's service account."""

    user_id: uuid.UUID | None  # None only for LOCAL_PRINCIPAL
    username: str
    display_name: str
    email: str | None
    groups: tuple[str, ...]
    is_platform_admin: bool


# Everyone, while authentication is off (no IdP configured). Nothing is protected then,
# so it may do everything.
LOCAL_PRINCIPAL = Principal(
    user_id=None,
    username="local",
    display_name="Local user",
    email=None,
    groups=(),
    is_platform_admin=True,
)


def identity_from_claims(claims: dict[str, Any], groups_claim: str) -> Identity:
    """Reads the standard OIDC claims, plus the groups claim the IdP was told to add."""
    subject = claims["sub"]
    username = _text(claims.get("preferred_username")) or _text(claims.get("email")) or subject
    groups = claims.get(groups_claim)
    email = _text(claims.get("email"))
    return Identity(
        issuer=claims["iss"],
        subject=subject,
        username=username,
        display_name=_text(claims.get("name")) or username,
        email=email.lower() if email else None,
        # Only a verified address proves that this person owns it.
        email_verified=claims.get("email_verified") is True,
        groups=tuple(g for g in groups if isinstance(g, str)) if isinstance(groups, list) else (),
    )


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None
