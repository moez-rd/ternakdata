from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from control_plane.catalogs.models import SQL_NAME_PATTERN, CatalogStatus
from control_plane.grants.models import AccessChange, Grant
from control_plane.ids import ShortId
from control_plane.issuer.subjects import Access
from control_plane.users.models import User
from control_plane.users.schemas import PersonRef
from control_plane.volumes.schemas import VolumeName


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
    table, view or volume in one."""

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
        description="A table or view in the namespace, in lowercase",
    )
    volume: VolumeName | None = Field(
        default=None,
        description="A volume in the namespace, which must exist. Without it and a table, all "
        "that the namespace holds",
    )

    @model_validator(mode="after")
    def _in_namespace(self) -> Self:
        if self.table is not None and self.volume is not None:
            raise ValueError("Give a table or a volume, not both")
        if self.namespace is None and (self.table is not None or self.volume is not None):
            raise ValueError("A table or volume is in a namespace: give that too")
        return self


class GrantState(StrEnum):
    APPLIED = "applied"
    NOT_APPLIED = "not_applied"
    WAITING_FOR_OBJECT = "waiting_for_object"


class GrantGive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receiver: Receiver
    object: GrantObject
    access: Access = Field(
        description="read: read the object and all it holds. write: also create, change and "
        "drop what it holds; a table itself can be changed and dropped, and a volume's files "
        "written and deleted. Write on a namespace that does not exist creates it. All people "
        "can only be given read"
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
        description="applied: the receiver has the access. not_applied: the catalog server does "
        "not have the grant as it is now; it is tried again until it does. waiting_for_object: "
        "nothing has the name yet"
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
            receiver=receiver_of(grant.user),
            object=GrantObject(
                catalog=grant.catalog.sql_name,
                namespace=_namespace_of(grant),
                table=grant.table_name,
                volume=grant.volume.name if grant.volume else None,
            ),
            access=grant.access,
            state=_state_of(grant),
            given_by=PersonRef.model_validate(grant.given_by) if grant.given_by else None,
            given_at=grant.given_at,
        )


class AccessChangeRead(BaseModel):
    """A change of people or grants that the catalog server does not have yet. It is tried
    again until it does."""

    losing: list[ReceiverRead] = Field(
        description="Who loses access by it: until it is applied they run no queries, and "
        "nothing runs as them. Empty if it only gives access"
    )

    @classmethod
    def of(cls, change: AccessChange, users: Mapping[UUID, User]) -> Self:
        """`users`: those who are still registered, by id."""
        losing = [receiver_of(users[user_id]) for user_id in change.losing if user_id in users]
        return cls(losing=[receiver_of(None), *losing] if change.all_people_lose else losing)


def _namespace_of(grant: Grant) -> list[str] | None:
    if grant.volume is not None:
        return [grant.volume.namespace]
    return grant.namespace.split(".") if grant.namespace else None


def _state_of(grant: Grant) -> GrantState:
    if grant.volume_id is not None:
        return GrantState.APPLIED
    # A catalog that is not active gets its grants when it is made.
    if not grant.applied and grant.catalog.status == CatalogStatus.ACTIVE:
        return GrantState.NOT_APPLIED
    return GrantState.APPLIED if grant.applied_to else GrantState.WAITING_FOR_OBJECT


def receiver_of(
    user: User | None,
) -> AllPeopleReceiver | PersonReceiverRead | ServiceAccountReceiverRead:
    if user is None:
        return AllPeopleReceiver(kind="all_people")
    if user.email is None:
        return ServiceAccountReceiverRead(
            kind="service_account", id=user.short_id, name=user.name or ""
        )
    return PersonReceiverRead(
        kind="person", user_id=user.id, email=user.email, display_name=user.display_name
    )
