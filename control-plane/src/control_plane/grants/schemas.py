from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from control_plane.catalogs.models import SQL_NAME_PATTERN
from control_plane.grants.models import Grant
from control_plane.ids import ShortId
from control_plane.issuer.subjects import Access
from control_plane.users.schemas import PersonRef


class AllPeopleReceiver(BaseModel):
    """The built-in group of every person of the project, without its service accounts."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["all_people"]


class PersonReceiver(BaseModel):
    """One person of the project."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["person"]
    user_id: UUID


class ServiceAccountReceiver(BaseModel):
    """One service account of the project."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["service_account"]
    id: ShortId


class PersonReceiverRead(PersonReceiver):
    email: str
    display_name: str | None = Field(description="Their name, from the IdP")


class ServiceAccountReceiverRead(ServiceAccountReceiver):
    name: str


Receiver = Annotated[
    AllPeopleReceiver | PersonReceiver | ServiceAccountReceiver, Field(discriminator="kind")
]
ReceiverRead = Annotated[
    AllPeopleReceiver | PersonReceiverRead | ServiceAccountReceiverRead, Field(discriminator="kind")
]


class GrantObject(BaseModel):
    """What a grant gives access to, with all it holds."""

    model_config = ConfigDict(extra="forbid")

    catalog: str = Field(description="The catalog's name in SQL", pattern=SQL_NAME_PATTERN)


class GrantGive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receiver: Receiver
    object: GrantObject
    access: Access = Field(
        description="read: read everything in the catalog. write: also create, change, drop "
        "and rename it. All people can only be given read"
    )

    @model_validator(mode="after")
    def _all_people_read(self) -> Self:
        if isinstance(self.receiver, AllPeopleReceiver) and self.access is not Access.READ:
            raise ValueError("All people can only be given read")
        return self


class GrantRead(BaseModel):
    id: ShortId
    receiver: ReceiverRead
    object: GrantObject
    access: Access
    given_by: PersonRef | None = Field(
        description="Who gave the access it has now. Unset once that person is removed, or "
        "when there was no login"
    )
    given_at: datetime

    @classmethod
    def of(cls, grant: Grant) -> Self:
        return cls(
            id=grant.short_id,
            receiver=_receiver_of(grant),
            object=GrantObject(catalog=grant.catalog.sql_name),
            access=grant.access,
            given_by=PersonRef.model_validate(grant.given_by) if grant.given_by else None,
            given_at=grant.given_at,
        )


def _receiver_of(
    grant: Grant,
) -> AllPeopleReceiver | PersonReceiverRead | ServiceAccountReceiverRead:
    user = grant.user
    if user is None:
        return AllPeopleReceiver(kind="all_people")
    if user.email is None:
        return ServiceAccountReceiverRead(
            kind="service_account", id=user.short_id, name=user.name or ""
        )
    return PersonReceiverRead(
        kind="person", user_id=user.id, email=user.email, display_name=user.display_name
    )
