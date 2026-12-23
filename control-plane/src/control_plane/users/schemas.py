from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.ids import NamedRef, ShortId
from control_plane.users.models import NAME_PATTERN

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+$"
    ),
]
ServiceAccountName = Annotated[str, StringConstraints(strip_whitespace=True, pattern=NAME_PATTERN)]


class ServiceAccountRef(BaseModel):
    """A service account, and the project it belongs to: names are unique only there."""

    id: ShortId
    name: str
    project: NamedRef


class PersonRef(BaseModel):
    """A person, as others see them."""

    model_config = ConfigDict(from_attributes=True)

    display_name: str | None = Field(description="Their name, from the IdP")
    email: str | None


class RunAsRead(BaseModel):
    """The service account a target, a run or a query endpoint runs as, as it is now."""

    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    name: str
    enabled: bool = Field(description="False: nothing runs as it")


class UserCreate(BaseModel):
    """A person to register. Service accounts are made in their project."""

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
