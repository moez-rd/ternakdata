from datetime import datetime
from typing import Annotated, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from control_plane.ids import NamedRef, ShortId
from control_plane.projects.schemas import DisplayName
from control_plane.sharing.objects.query_endpoint import Description, SharedEndpointRead
from control_plane.sharing.protocols.registry import ProtocolKind
from control_plane.users.schemas import Email, ServiceAccountRef


def _unique(protocols: list[str]) -> list[str]:
    if len(protocols) != len(set(protocols)):
        raise ValueError("Name each protocol once")
    return protocols


Protocols = Annotated[
    list[ProtocolKind],
    AfterValidator(_unique),
    Field(description="How its consumers may call its endpoints. Empty: not at all, for now"),
]


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    description: Description = ""
    protocols: Protocols = ["http"]


class CollectionUpdate(BaseModel):
    """Only what is given changes."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    description: Description | None = None
    protocols: Protocols | None = None


class CollectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    display_name: str
    description: str
    protocols: list[ProtocolKind]
    created_at: datetime
    updated_at: datetime


class SharedCollectionRead(BaseModel):
    """A collection as its consumers see it: its endpoints and how to call them, not their
    queries."""

    project: NamedRef = Field(description="The project it belongs to")
    id: ShortId
    display_name: str
    description: str
    protocols: list[ProtocolKind]
    endpoints: list[SharedEndpointRead]


class ProtocolRead(BaseModel):
    kind: ProtocolKind
    title: str
    description: str
    objects: list[str] = Field(description="The kinds of object it reads")


class ConsumerAdd(BaseModel):
    """Who: a person, registered now if they are not yet, or a service account of any
    project."""

    model_config = ConfigDict(extra="forbid")

    email: Email | None = None
    service_account: ShortId | None = Field(default=None, description="Its id")

    @model_validator(mode="after")
    def _one_of(self) -> Self:
        if (self.email is None) == (self.service_account is None):
            raise ValueError("Give one of email or service_account")
        return self


class ConsumerRead(BaseModel):
    user_id: UUID
    email: str | None
    service_account: ServiceAccountRef | None = Field(description="Unset for a person")
    display_name: str | None
    pending: bool = Field(description="Registered, but has not logged in yet")
    added_at: datetime
