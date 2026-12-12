from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)

from control_plane.oauth.clients import check_redirect_uri


def _redirect_uri(value: str) -> str:
    check_redirect_uri(value)
    return value


RedirectUri = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2048), AfterValidator(_redirect_uri)
]


class AuthorizationRead(BaseModel):
    """What the consent page shows: which app asks to act as whom."""

    id: UUID
    client_id: str
    client_name: str
    registered: bool = Field(
        description="True: a platform admin registered the app. False: it is known by the "
        "metadata document at its client_id"
    )
    redirect_uri: str = Field(description="Where the browser goes back to after the decision")
    scope: str


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allow: bool


class DecisionRead(BaseModel):
    redirect_to: str = Field(description="Where to send the browser: back to the app")


class ConnectedAppRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    client_id: str
    client_name: str
    created_at: datetime
    last_used_at: datetime | None


class McpClientCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    redirect_uris: list[RedirectUri] = Field(min_length=1, max_length=20)


class McpClientRead(BaseModel):
    client_id: str = Field(description="What the agent is configured with")
    name: str
    redirect_uris: list[str]
    created_at: datetime
