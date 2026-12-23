from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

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


# Kept in lowercase: the catalog server compares names without case. Any name it may hold,
# not only what the control plane itself would create; a dot separates a namespace's levels.
NamespaceLevel = Annotated[
    str, StringConstraints(pattern=r"^[^.\x00-\x1f\x7f]+$", max_length=128, to_lower=True)
]
TableName = Annotated[
    str, StringConstraints(pattern=r"^[^\x00-\x1f\x7f]+$", max_length=128, to_lower=True)
]


class GrantObject(BaseModel):
    """What a grant gives access to, with all it holds: a catalog, a namespace of it, or a
    table or view in one."""

    model_config = ConfigDict(extra="forbid")

    catalog: str = Field(description="The catalog's name in SQL", pattern=SQL_NAME_PATTERN)
    namespace: list[NamespaceLevel] | None = Field(
        default=None,
        min_length=1,
        max_length=4,
        description="Its levels, outermost first, in lowercase. Without it, the whole catalog",
    )
    table: TableName | None = Field(
        default=None,
        description="A table or view in the namespace, in lowercase. Without it, all of them",
    )

    @model_validator(mode="after")
    def _table_in_namespace(self) -> Self:
        if self.table is not None and self.namespace is None:
            raise ValueError("A table is in a namespace: give that too")
        return self


class GrantState(StrEnum):
    APPLIED = "applied"
    WAITING_FOR_OBJECT = "waiting_for_object"


class GrantGive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receiver: Receiver
    object: GrantObject
    access: Access = Field(
        description="read: read the object and all it holds. write: also create, change and "
        "drop what it holds; a table itself can be changed and dropped. Write on a namespace "
        "that does not exist creates it. All people can only be given read"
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
    state: GrantState = Field(
        description="applied: the receiver has the access. waiting_for_object: nothing has the "
        "name yet"
    )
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
            object=GrantObject(
                catalog=grant.catalog.sql_name,
                namespace=grant.namespace.split(".") if grant.namespace else None,
                table=grant.table_name,
            ),
            access=grant.access,
            state=GrantState.APPLIED if grant.applied_to else GrantState.WAITING_FOR_OBJECT,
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
