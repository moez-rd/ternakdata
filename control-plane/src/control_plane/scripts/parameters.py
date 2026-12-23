"""The parameters of a script: values its job sets, which the code reads as
ternakdata.parameters["name"]."""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Annotated, Any, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
    model_validator,
)

from control_plane.sharing.objects.query_endpoint import ParameterType

ParameterName = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
# A parameter's value, as JSON has it.
Value = StrictBool | StrictInt | StrictFloat | StrictStr


_EXPECTED = {
    ParameterType.STRING: "expected text",
    ParameterType.INTEGER: "expected a whole number",
    ParameterType.NUMBER: "expected a number, as in 12.5",
    ParameterType.BOOLEAN: "expected true or false",
    ParameterType.DATE: "expected a date, as in 2026-12-31",
}


def _is_date(text: str) -> bool:
    try:
        return len(text) == 10 and date.fromisoformat(text) is not None
    except ValueError:
        return False


def _value_of(kind: ParameterType, value: Value) -> Value:
    """A value for a parameter of type `kind`, checked. ValueError says what was expected."""
    number = isinstance(value, int | float) and not isinstance(value, bool)
    match kind:
        case ParameterType.STRING if isinstance(value, str):
            return value
        case ParameterType.INTEGER if number and isinstance(value, int):
            return value
        case ParameterType.NUMBER if number:
            return value
        case ParameterType.BOOLEAN if isinstance(value, bool):
            return value
        case ParameterType.DATE if isinstance(value, str) and _is_date(value):
            return value
    raise ValueError(_EXPECTED[kind])


class ScriptParameter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ParameterName
    type: ParameterType
    value: Value = Field(
        description="Of the parameter's type; a date is YYYY-MM-DD, and a datetime.date in the code"
    )

    @model_validator(mode="after")
    def _check_value(self) -> Self:
        try:
            _value_of(self.type, self.value)
        except ValueError as error:
            raise ValueError(f"{self.name}: {error}") from None
        return self


def _unique_names(parameters: list[ScriptParameter]) -> list[ScriptParameter]:
    names = [parameter.name for parameter in parameters]
    if len(names) != len(set(names)):
        raise ValueError("Two parameters have the same name")
    return parameters


ScriptParameters = Annotated[
    list[ScriptParameter], Field(max_length=20), AfterValidator(_unique_names)
]


def with_values(
    parameters: Sequence[Mapping[str, Any]], values: Mapping[str, Value]
) -> list[dict[str, Any]]:
    """The stored `parameters`, with these other values for some of them. ValueError says what
    is wrong with a value."""
    unknown = sorted(values.keys() - {parameter["name"] for parameter in parameters})
    if unknown:
        raise ValueError(f"no parameter named {', '.join(unknown)}")
    changed = []
    for parameter in parameters:
        name = parameter["name"]
        value = values.get(name, parameter["value"])
        try:
            changed.append({**parameter, "value": _value_of(parameter["type"], value)})
        except ValueError as error:
            raise ValueError(f"{name}: {error}") from None
    return changed
