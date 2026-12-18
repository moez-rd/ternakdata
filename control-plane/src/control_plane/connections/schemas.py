from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PlainValidator, SecretStr, computed_field

from control_plane.projects.schemas import DisplayName, Slug
from ternakdata_connectors.base import Settings
from ternakdata_connectors.registry import CONNECTORS, any_of, variants

Secret = Annotated[SecretStr, Field(max_length=5000)]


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

    @computed_field(description="Where the system is: host:port/database, a base URL")
    @property
    def address(self) -> str:
        return self.settings.address()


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
        raise ValueError("Expected an object")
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


class SourceObjectRead(BaseModel):
    """A table the connection may read; for a connector that reads files, a folder (a/b/),
    without columns."""

    model_config = ConfigDict(from_attributes=True)

    name: str
    columns: list[SourceColumnRead]
    primary_key: list[str] = Field(description="Empty when the table has no primary key")


def _items() -> Any:
    """Any item of a connector that samples, for the API schema."""
    return any_of(
        [c.source.item_model() for c in CONNECTORS.values() if "sample" in c.capabilities]
    )


Item = Annotated[
    dict[str, Any],
    PlainValidator(_object, json_schema_input_type=_items()),
    Field(description="An item of the connection's kind, such as a REST API resource"),
]


class SampleRequest(BaseModel):
    """An item to try, as an ingestion would read it. A child item, such as a REST API
    resource with {orders.id} in its path, needs its parent."""

    model_config = ConfigDict(extra="forbid")

    item: Item
    parent: Item | None = None


class SampleRead(BaseModel):
    """The first page of an item. Nothing is saved."""

    url: str = Field(description="What was asked, without the secret")
    data_selector: str | None = Field(description="Where the rows were found; None: the body")
    rows: list[dict[str, Any]] = Field(description="The first rows, at most 20")
    row_count: int = Field(description="The rows on the first page")
