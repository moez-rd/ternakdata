from collections.abc import Mapping, Set
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from control_plane.catalogs.models import SQL_NAME_PATTERN, CatalogStatus
from control_plane.grants.models import AccessChange, Grant
from control_plane.groups.models import Group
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


class GroupReceiver(BaseModel):
    """A group of the project that its owners made: everyone in it."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["group"]
    id: ShortId


class PersonReceiverRead(PersonReceiver):
    email: str
    display_name: str | None = Field(description="Their name, from the IdP")


class ServiceAccountReceiverRead(ServiceAccountReceiver):
    name: str


class GroupReceiverRead(GroupReceiver):
    display_name: str


Receiver = Annotated[
    AllPeopleReceiver | PersonReceiver | ServiceAccountReceiver | GroupReceiver,
    Field(discriminator="kind"),
]
ReceiverRead = Annotated[
    AllPeopleReceiver | PersonReceiverRead | ServiceAccountReceiverRead | GroupReceiverRead,
    Field(discriminator="kind"),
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
            receiver=receiver_of(grant.receiver),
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


class MissingGrantRead(BaseModel):
    """A grant that the run-as account lacks: without it, runs or calls fail."""

    access: Access
    object: GrantObject = Field(description="What to give the account the access on")
    message: str = Field(description="The same in a sentence, with the account and the object")


class AccessChangeRead(BaseModel):
    """A change of people, groups or grants that the catalog server does not have yet. It is tried
    again until it does."""

    losing: list[ReceiverRead] = Field(
        description="Who loses access by it: until it is applied they run no queries, and "
        "nothing runs as them. A group stands for everyone in it. Empty if it only gives access"
    )

    @classmethod
    def of(
        cls, change: AccessChange, users: Mapping[UUID, User], groups: Mapping[Group, Set[UUID]]
    ) -> Self:
        """`users`: those who are still registered, by id. `groups`: those still there, each with
        the ids of who is in it."""
        losing = [group for group in groups if group.id in change.groups_lose]
        named = {user_id for group in losing for user_id in groups[group]}
        alone = [users[id_] for id_ in change.losing if id_ in users and id_ not in named]
        everyone = [None] if change.all_people_lose else []
        return cls(losing=[receiver_of(each) for each in (*everyone, *losing, *alone)])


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
    receiver: User | Group | None,
) -> AllPeopleReceiver | PersonReceiverRead | ServiceAccountReceiverRead | GroupReceiverRead:
    if receiver is None:
        return AllPeopleReceiver(kind="all_people")
    if isinstance(receiver, Group):
        return GroupReceiverRead(
            kind="group", id=receiver.short_id, display_name=receiver.display_name
        )
    if receiver.email is None:
        return ServiceAccountReceiverRead(
            kind="service_account", id=receiver.short_id, name=receiver.name or ""
        )
    return PersonReceiverRead(
        kind="person",
        user_id=receiver.id,
        email=receiver.email,
        display_name=receiver.display_name,
    )
