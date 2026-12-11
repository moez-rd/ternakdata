import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from control_plane.ports import QueryArg
from control_plane.projects.schemas import DisplayName, Slug
from control_plane.queries.schemas import MAX_ROWS
from control_plane.users.schemas import UserRef


class ParameterType(StrEnum):
    STRING = "string"
    INTEGER = "integer"
    NUMBER = "number"
    BOOLEAN = "boolean"
    # YYYY-MM-DD.
    DATE = "date"


# Names a call of an endpoint keeps for itself, in the query string.
RESERVED_NAMES = frozenset({"format", "limit"})
_INTEGER = re.compile(r"[+-]?\d{1,19}")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")
_LONG = 2**63


def parse_value(kind: ParameterType, text: str) -> QueryArg:
    """A parameter's value from its text, as a query string gives it. ValueError says
    what was expected."""
    match kind:
        case ParameterType.STRING:
            return text
        case ParameterType.INTEGER:
            if _INTEGER.fullmatch(text) and -_LONG <= int(text) < _LONG:
                return int(text)
            raise ValueError("expected a whole number")
        case ParameterType.NUMBER:
            try:
                if _NUMBER.fullmatch(text):
                    return Decimal(text)
            except InvalidOperation:
                pass
            raise ValueError("expected a number, as in 12.5")
        case ParameterType.BOOLEAN:
            if text.lower() in ("true", "false"):
                return text.lower() == "true"
            raise ValueError("expected true or false")
        case ParameterType.DATE:
            try:
                if len(text) == 10:
                    return date.fromisoformat(text)
            except ValueError:
                pass
            raise ValueError("expected a date, as in 2026-12-31")


def _not_reserved(name: str) -> str:
    if name in RESERVED_NAMES:
        raise ValueError(f"{name} is kept for the call itself: name the parameter otherwise")
    return name


ParameterName = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$"),
    AfterValidator(_not_reserved),
]


class EndpointParameter(BaseModel):
    """A named parameter of the endpoint's query (:name). The caller gives its value in
    the query string; without a default, it must."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    name: ParameterName = Field(description="As in the query, without the colon")
    type: ParameterType
    default: str | None = Field(
        default=None,
        max_length=1000,
        description="Its value when the caller gives none, as in a query string. Unset: "
        "the caller must give one",
    )
    description: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def _check_default(self) -> Self:
        if self.default is not None:
            try:
                parse_value(self.type, self.default)
            except ValueError as error:
                raise ValueError(f"default of {self.name}: {error}") from None
        return self


def _unique_names(parameters: list[EndpointParameter]) -> list[EndpointParameter]:
    names = [p.name for p in parameters]
    if len(names) != len(set(names)):
        raise ValueError("Two parameters have the same name")
    return parameters


Parameters = Annotated[list[EndpointParameter], Field(max_length=20), AfterValidator(_unique_names)]
Sql = Annotated[str, Field(min_length=1, max_length=100_000)]
Description = Annotated[str, Field(max_length=2000)]
MaxRows = Annotated[int, Field(ge=1, le=MAX_ROWS, description="The most rows one call returns")]


class EndpointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    description: Description = ""
    sql: Sql = Field(
        description="One query that reads the project's catalogs, naming tables in full "
        "(catalog.namespace.table), with a named parameter (:name) for each value the "
        "caller gives"
    )
    parameters: Parameters = []
    max_rows: MaxRows = 1000


class EndpointUpdate(BaseModel):
    """Only what is given changes. The query and its parameters are checked together."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    description: Description | None = None
    sql: Sql | None = None
    parameters: Parameters | None = None
    max_rows: MaxRows | None = None


class EndpointRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    slug: str
    display_name: str
    description: str
    sql: str
    parameters: list[EndpointParameter]
    max_rows: int
    created_at: datetime
    updated_at: datetime


class SharedEndpointRead(BaseModel):
    """An endpoint as its consumers see it: how to call it, not its query."""

    project: str = Field(description="Slug of the project it belongs to")
    slug: str
    display_name: str
    description: str
    parameters: list[EndpointParameter]
    max_rows: int


class ConsumerAdd(UserRef):
    pass


class ConsumerRead(BaseModel):
    user_id: UUID
    email: str | None
    name: str | None = Field(description="A service account's name")
    subject: str | None
    display_name: str | None
    pending: bool = Field(description="Registered, but has not logged in yet")
    added_at: datetime
