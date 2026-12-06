from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

from control_plane.connections.models import ConnectionKind
from control_plane.projects.schemas import DisplayName, Slug

SslMode = Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=63)]
# A PostgreSQL schema name, as the runner accepts it.
SchemaName = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]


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


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    kind: Literal[ConnectionKind.POSTGRES] = ConnectionKind.POSTGRES
    settings: PostgresSettings
    # Write-only: never returned. Use a user that may only read, on the tables to copy.
    password: SecretStr = Field(max_length=1000)


class ConnectionUpdate(BaseModel):
    """Only what is given changes. A password, once given, can be replaced but not read."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    settings: PostgresSettings | None = None
    password: SecretStr | None = Field(default=None, max_length=1000)


class ConnectionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    kind: ConnectionKind
    settings: PostgresSettings
    created_at: datetime
    updated_at: datetime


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
