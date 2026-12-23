from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from control_plane.catalogs.models import SQL_NAME_PATTERN
from control_plane.grants.models import Grant, ReceiverKind
from control_plane.ids import ShortId
from control_plane.issuer.subjects import Access
from control_plane.users.schemas import PersonRef


class Receiver(BaseModel):
    """Who a grant is given to."""

    model_config = ConfigDict(extra="forbid")

    kind: ReceiverKind = Field(
        description="all_people: the built-in group of every person of the project, without "
        "its service accounts"
    )


class GrantObject(BaseModel):
    """What a grant gives access to, with all it holds."""

    model_config = ConfigDict(extra="forbid")

    catalog: str = Field(description="The catalog's name in SQL", pattern=SQL_NAME_PATTERN)


class GrantGive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    receiver: Receiver
    object: GrantObject
    access: Literal[Access.READ]


class GrantRead(BaseModel):
    id: ShortId
    receiver: Receiver
    object: GrantObject
    access: Access
    given_by: PersonRef | None = Field(
        description="Unset once that person is removed, or when there was no login"
    )
    given_at: datetime

    @classmethod
    def of(cls, grant: Grant) -> Self:
        return cls(
            id=grant.short_id,
            receiver=Receiver(kind=grant.receiver),
            object=GrantObject(catalog=grant.catalog.sql_name),
            access=grant.access,
            given_by=PersonRef.model_validate(grant.given_by) if grant.given_by else None,
            given_at=grant.given_at,
        )
