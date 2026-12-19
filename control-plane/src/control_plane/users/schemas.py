from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from control_plane.users.models import NAME_PATTERN

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$"
    ),
]
ServiceAccountName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=NAME_PATTERN)]


class UserRef(BaseModel):
    """Who: a person by email, or a service account by its name.

    A person not registered yet is registered by email: they can then log in with an IdP
    account whose verified email is this one. A name must be a service account's that
    exists.
    """

    model_config = ConfigDict(extra="forbid")

    email: Email | None = None
    name: ServiceAccountName | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.email is None) == (self.name is None):
            raise ValueError("Give one of email or name")
        return self


class UserCreate(BaseModel):
    """A person to register. Service accounts are made under /service-accounts."""

    model_config = ConfigDict(extra="forbid")

    email: Email
    is_platform_admin: bool = False


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_platform_admin: bool


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: str | None
    subject: str | None
    username: str | None
    display_name: str | None
    picture: str | None
    is_platform_admin: bool
    pending: bool  # registered, but has not logged in yet
    created_at: datetime
