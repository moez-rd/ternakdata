from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from control_plane.members.models import ProjectRole
from control_plane.users.schemas import ServiceAccountName, Subject

TokenName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ServiceAccountCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ServiceAccountName
    # Its subject at the IdP, if it also calls with the IdP's tokens (client credentials).
    subject: Subject | None = None


class ServiceAccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ServiceAccountName


class ServiceAccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    subject: str | None
    created_at: datetime


class ProjectAccess(BaseModel):
    project: str
    role: ProjectRole


class EndpointAccess(BaseModel):
    project: str
    endpoint: str


class ServiceAccountDetail(ServiceAccountRead):
    """A service account, with what it may reach."""

    projects: list[ProjectAccess] = Field(description="The projects it is a member of")
    endpoints: list[EndpointAccess] = Field(description="The endpoints shared with it")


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
