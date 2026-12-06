from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$"
    ),
]
Subject = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class UserRef(BaseModel):
    """Who: a person by email, or an agent's service account by its subject at the IdP.

    Someone not registered yet is registered by this: a person can then log in with an
    IdP account whose verified email is this one.
    """

    model_config = ConfigDict(extra="forbid")

    email: Email | None = None
    subject: Subject | None = None

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.email is None) == (self.subject is None):
            raise ValueError("Give either email or subject")
        return self


class UserCreate(UserRef):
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
    is_platform_admin: bool
    pending: bool  # registered, but has not logged in yet
    created_at: datetime
