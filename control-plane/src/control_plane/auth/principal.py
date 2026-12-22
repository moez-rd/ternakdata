import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

MAX_PICTURE_LENGTH = 2048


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
    picture: str | None = None


@dataclass(frozen=True)
class Principal:
    """Who is calling, as a registered user: a person, or a service account."""

    user_id: uuid.UUID | None  # None only for LOCAL_PRINCIPAL
    username: str
    display_name: str
    email: str | None
    groups: tuple[str, ...]
    is_platform_admin: bool
    picture: str | None = None

    @property
    def is_service_account(self) -> bool:
        return self.user_id is not None and self.email is None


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
        picture=_picture_url(claims.get("picture")),
    )


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _picture_url(value: Any) -> str | None:
    if not isinstance(value, str) or not (0 < len(value) <= MAX_PICTURE_LENGTH):
        return None
    if value != value.strip() or any(ch.isspace() for ch in value):
        return None
    parsed = urlsplit(value)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return value
