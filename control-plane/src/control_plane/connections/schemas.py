from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from control_plane.connections.models import ConnectionKind
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.sources.types import (
    ApiKeyAuth,
    BasicAuth,
    BearerAuth,
    HeaderName,
    HeaderValue,
    HttpUrl,
    NoAuth,
    OAuth2ClientCredentials,
    RestAuth,
    RestResource,
    UrlPath,
)

__all__ = [
    "ApiKeyAuth",
    "BasicAuth",
    "BearerAuth",
    "ConnectionCreate",
    "ConnectionRead",
    "ConnectionUpdate",
    "NoAuth",
    "OAuth2ClientCredentials",
    "PostgresConnectionCreate",
    "PostgresConnectionRead",
    "PostgresSettings",
    "RestApiConnectionCreate",
    "RestApiConnectionRead",
    "RestApiSettings",
    "RestAuth",
    "SampleRead",
    "SampleRequest",
    "SourceColumnRead",
    "SourceTableRead",
]

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=63)]
# A PostgreSQL schema name, as the runner accepts it.
SchemaName = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]
Secret = Annotated[SecretStr, Field(max_length=5000)]


class PostgresSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
    port: int = Field(default=5432, ge=1, le=65535)
    database: Name
    user: Name
    sslmode: SslMode = Field(
        default="prefer",
        description="As libpq's sslmode. verify-full checks the server's certificate and name",
    )


class RestApiSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: HttpUrl = Field(description="Resource paths are under it")
    auth: RestAuth = Field(default_factory=NoAuth)
    headers: dict[HeaderName, HeaderValue] = Field(
        default={}, max_length=20, description="Sent with every request. Not for secrets"
    )
    check_path: UrlPath | None = Field(
        default=None,
        description="A path that answers 2xx when the API can be used, to test the connection",
    )


class PostgresConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    kind: Literal[ConnectionKind.POSTGRES] = ConnectionKind.POSTGRES
    settings: PostgresSettings
    # Write-only: never returned. Use a user that may only read, on the tables to copy.
    secret: Secret = Field(description="The user's password")


class RestApiConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    kind: Literal[ConnectionKind.REST_API]
    settings: RestApiSettings
    # Write-only: never returned.
    secret: Secret | None = Field(
        default=None,
        description="The token, API key, password or client secret, as auth says. None "
        "without auth",
    )


ConnectionCreate = Annotated[
    PostgresConnectionCreate | RestApiConnectionCreate, Field(discriminator="kind")
]


class ConnectionUpdate(BaseModel):
    """Only what is given changes. A secret, once given, can be replaced but not read."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    settings: PostgresSettings | RestApiSettings | None = Field(
        default=None, description="Of the connection's kind"
    )
    secret: Secret | None = Field(default=None, description="Replaces the saved secret")


class _ConnectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    created_at: datetime
    updated_at: datetime


class PostgresConnectionRead(_ConnectionRead):
    kind: Literal[ConnectionKind.POSTGRES]
    settings: PostgresSettings


class RestApiConnectionRead(_ConnectionRead):
    kind: Literal[ConnectionKind.REST_API]
    settings: RestApiSettings


ConnectionRead = Annotated[
    PostgresConnectionRead | RestApiConnectionRead, Field(discriminator="kind")
]


class SourceColumnRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    type: str
    nullable: bool


class SourceTableRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    columns: list[SourceColumnRead]
    primary_key: list[str] = Field(description="Empty when the table has no primary key")


class SampleRequest(BaseModel):
    """A resource to try, as an ingestion would read it. A child resource needs its parent,
    for the value in its path."""

    model_config = ConfigDict(extra="forbid")

    resource: RestResource
    parent: RestResource | None = None


class SampleRead(BaseModel):
    """The first page of a resource. Nothing is saved."""

    url: str = Field(description="What was asked, without the secret")
    data_selector: str | None = Field(description="Where the rows were found; None: the body")
    rows: list[dict[str, Any]] = Field(description="The first rows, at most 20")
    row_count: int = Field(description="The rows on the first page")
