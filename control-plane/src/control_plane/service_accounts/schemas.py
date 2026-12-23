from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.ids import NamedRef, ShortId
from control_plane.targets.schemas import TargetRead
from control_plane.users.schemas import ServiceAccountName

TokenName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ServiceAccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ServiceAccountName


class ServiceAccountUpdate(BaseModel):
    """Only what is given changes."""

    model_config = ConfigDict(extra="forbid")

    name: ServiceAccountName | None = None
    enabled: bool | None = Field(
        default=None,
        description="Disabling an account refuses all its tokens at once, and what runs as it, "
        "targets and query endpoints, cannot run. Enabling it makes both work again, but for "
        "tokens revoked or expired",
    )


class ServiceAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    name: str
    enabled: bool = Field(description="False: all its tokens are refused, and nothing runs as it")
    created_at: datetime


class CollectionAccess(BaseModel):
    project: NamedRef
    collection: NamedRef


class ServiceAccountDetail(ServiceAccountRead):
    """A service account, with what runs as it and what it may reach besides its project."""

    targets: list[TargetRead] = Field(
        description="The ingestions, transformations and scripts of its project that run as it. "
        "A script has the id and the name of its job"
    )
    endpoints: list[NamedRef] = Field(
        description="The query endpoints of its project that run as it"
    )
    collections: list[CollectionAccess] = Field(
        description="The collections given to it, of this project or another"
    )


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: TokenName
    expires_in_days: Literal[30, 90, 365] | None = Field(
        default=90, description="None: valid until it is revoked"
    )


class TokenRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    prefix: str = Field(description="Its first characters, to tell it apart")
    created_at: datetime
    expires_at: datetime | None
    last_used_at: datetime | None
    revoked_at: datetime | None


class TokenCreated(TokenRead):
    token: str = Field(description="The token itself. Shown only now: only its hash is kept")
