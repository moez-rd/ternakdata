from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from control_plane.projects.schemas import DisplayName, Slug
from control_plane.sharing.objects.query_endpoint import Description, SharedEndpointRead
from control_plane.sharing.protocols.registry import ProtocolKind
from control_plane.users.schemas import UserRef


def _unique(protocols: list[str]) -> list[str]:
    if len(protocols) != len(set(protocols)):
        raise ValueError("Name each protocol once")
    return protocols


Protocols = Annotated[
    list[ProtocolKind],
    AfterValidator(_unique),
    Field(description="How consumers may read the share. Empty: not at all, for now"),
]


class ShareCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    description: Description = ""
    protocols: Protocols = ["http"]


class ShareUpdate(BaseModel):
    """Only what is given changes."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    description: Description | None = None
    protocols: Protocols | None = None


class ShareRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    description: str
    protocols: list[ProtocolKind]
    created_at: datetime
    updated_at: datetime


class SharedShareRead(BaseModel):
    """A share as its consumers see it: what they may read and how, not the queries."""

    project: str = Field(description="Slug of the project it belongs to")
    slug: str
    display_name: str
    description: str
    protocols: list[ProtocolKind]
    endpoints: list[SharedEndpointRead]


class ProtocolRead(BaseModel):
    kind: ProtocolKind
    title: str
    description: str
    objects: list[str] = Field(description="The kinds of object it reads")


class ConsumerAdd(UserRef):
    pass


class ConsumerRead(BaseModel):
    user_id: UUID
    email: str | None
    name: str | None = Field(description="A service account's name")
    subject: str | None
    display_name: str | None
    pending: bool = Field(description="Registered, but has not logged in yet")
    added_at: datetime
