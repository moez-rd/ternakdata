from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainValidator, SecretStr, model_validator

from control_plane.projects.schemas import DisplayName, Slug
from ternakdata_connectors.base import Settings
from ternakdata_connectors.registry import CONNECTORS, any_of, variants
from ternakdata_connectors.rest_api.models import RestResource

Secret = Annotated[SecretStr, Field(max_length=5000)]
# A PostgreSQL schema name, as the runner accepts it.
SchemaName = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]


class ConnectionCreateBase(BaseModel):
    """What every kind of connection is created with. ConnectionCreate is one of each kind."""

    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    kind: str
    settings: Settings
    # Write-only: never returned.
    secret: Secret | None = None


class ConnectionReadBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    kind: str
    settings: Settings
    created_at: datetime
    updated_at: datetime


if TYPE_CHECKING:
    ConnectionCreate = ConnectionCreateBase
    ConnectionRead = ConnectionReadBase
else:
    # PostgresConnectionCreate, RestApiConnectionCreate, ...: one per connector.
    ConnectionCreate = variants(
        lambda connector: ConnectionCreateBase,
        "ConnectionCreate",
        lambda connector: {
            "settings": (connector.settings, ...),
            "secret": (
                Secret if connector.secret.always else Secret | None,
                Field(
                    ... if connector.secret.always else None,
                    description=connector.secret.description,
                ),
            ),
        },
    )
    ConnectionRead = variants(
        lambda connector: ConnectionReadBase,
        "ConnectionRead",
        lambda connector: {"settings": (connector.settings, ...)},
    )


def _object(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Settings are an object")
    return value


class ConnectionUpdate(BaseModel):
    """Only what is given changes. A secret, once given, can be replaced but not read."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    # Checked against the connection's own kind, in the service.
    settings: Annotated[
        dict[str, Any] | None,
        PlainValidator(
            lambda value: None if value is None else _object(value),
            json_schema_input_type=any_of([c.settings for c in CONNECTORS.values()] + [None]),
        ),
    ] = Field(default=None, description="Of the connection's kind")
    secret: Secret | None = Field(default=None, description="Replaces the saved secret")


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

    @model_validator(mode="after")
    def _check_parent(self) -> Self:
        wanted = self.resource.parent
        if wanted is not None and (self.parent is None or self.parent.name != wanted[0]):
            raise ValueError(
                f"Resource {self.resource.name} reads from {wanted[0]}: send it as the parent"
            )
        return self


class SampleRead(BaseModel):
    """The first page of a resource. Nothing is saved."""

    url: str = Field(description="What was asked, without the secret")
    data_selector: str | None = Field(description="Where the rows were found; None: the body")
    rows: list[dict[str, Any]] = Field(description="The first rows, at most 20")
    row_count: int = Field(description="The rows on the first page")
