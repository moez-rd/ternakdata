"""The query endpoint, the one kind of object a collection holds so far: a query of the
project with typed parameters, which others call with values for them."""

import re
from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from control_plane.grants.schemas import MissingGrantRead
from control_plane.ids import NamedRef, ShortId
from control_plane.ports import QueryArg
from control_plane.projects.schemas import DisplayName
from control_plane.queries.schemas import MAX_ROWS
from control_plane.users.schemas import RunAsRead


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


RUN_AS = "The service account of the project its calls run as, whoever makes them"


class EndpointCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName
    description: Description = ""
    run_as_id: ShortId = Field(description=RUN_AS)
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
    run_as_id: ShortId | None = None
    sql: Sql | None = None
    parameters: Parameters | None = None
    max_rows: MaxRows | None = None


class EndpointRead(BaseModel):
    id: ShortId
    display_name: str
    description: str
    run_as: RunAsRead = Field(description=RUN_AS)
    sql: str
    parameters: list[EndpointParameter]
    max_rows: int
    missing_grants: list[MissingGrantRead] = Field(
        description="What its run-as account lacks to read what the query names: calls fail "
        "until an owner gives it"
    )
    collections: list[NamedRef] = Field(description="The collections that hold it")
    created_at: datetime
    updated_at: datetime


class SharedEndpointRead(BaseModel):
    """An endpoint as its consumers see it: how to call it, not its query."""

    model_config = ConfigDict(from_attributes=True)

    id: ShortId
    display_name: str
    description: str
    parameters: list[EndpointParameter]
    max_rows: int


def parameters_of(stored: Iterable[dict[str, Any]]) -> list[EndpointParameter]:
    return [EndpointParameter.model_validate(p) for p in stored]


def stored(parameters: Sequence[EndpointParameter]) -> list[dict[str, Any]]:
    return [p.model_dump(mode="json") for p in parameters]


def call_args(
    parameters: Sequence[EndpointParameter], values: Sequence[tuple[str, str]]
) -> dict[str, QueryArg]:
    """The query's arguments, from the caller's values as text (a query string) and the
    parameters' defaults. ValueError says what is wrong."""
    by_name = {p.name: p for p in parameters}
    if repeated := sorted(
        name for name, count in Counter(n for n, _ in values).items() if count > 1
    ):
        raise ValueError(f"Give each parameter once: {_list(repeated)}")
    given = dict(values)
    if unknown := sorted(set(given) - set(by_name)):
        takes = f"it takes {_list(by_name)}" if by_name else "it takes none"
        raise ValueError(f"The endpoint has no parameter {_list(unknown)}: {takes}")
    args: dict[str, QueryArg] = {}
    for name, parameter in by_name.items():
        text = given.get(name, parameter.default)
        if text is None:
            raise ValueError(f"Give a value for the parameter {name}")
        try:
            args[name] = parse_value(parameter.type, text)
        except ValueError as error:
            raise ValueError(f"The parameter {name}: {error}") from None
    return args


def _list(names: Iterable[str]) -> str:
    return ", ".join(names)
