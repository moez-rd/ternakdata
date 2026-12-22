"""Python: a .py file, run by the Python runner (runners/python) with a Spark of the run's
own, on the catalogs its settings name."""

import re
from collections.abc import Callable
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

from control_plane.catalogs.models import SQL_NAME_PATTERN
from control_plane.sharing.objects.query_endpoint import ParameterType
from control_plane.transformations.kinds.base import Catalogs, SpecParts, TransformationKind

CatalogName = Annotated[str, StringConstraints(pattern=SQL_NAME_PATTERN)]
ParameterName = Annotated[str, StringConstraints(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
# A parameter's value in a run request, as JSON has it.
Value = StrictBool | StrictInt | StrictFloat | StrictStr


EXPECTED = {
    ParameterType.STRING: "expected text",
    ParameterType.INTEGER: "expected a whole number",
    ParameterType.NUMBER: "expected a number, as in 12.5",
    ParameterType.BOOLEAN: "expected true or false",
    ParameterType.DATE: "expected a date, as in 2026-12-31",
}
_INTEGER = re.compile(r"[+-]?\d{1,19}")
_NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?")


def _is_date(text: str) -> bool:
    try:
        return len(text) == 10 and date.fromisoformat(text) is not None
    except ValueError:
        return False


def value_of(kind: ParameterType, value: Value) -> Value:
    """A run request's value for a parameter of type `kind`, checked. ValueError says what
    was expected."""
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
    raise ValueError(EXPECTED[kind])


def parse_default(kind: ParameterType, text: str) -> Value:
    """A parameter's default, written as text, as a run request's value."""
    match kind:
        case ParameterType.STRING:
            return text
        case ParameterType.INTEGER if _INTEGER.fullmatch(text):
            return int(text)
        case ParameterType.NUMBER if _NUMBER.fullmatch(text):
            return float(text)
        case ParameterType.BOOLEAN if text.lower() in ("true", "false"):
            return text.lower() == "true"
        case ParameterType.DATE if _is_date(text):
            return text
    raise ValueError(EXPECTED[kind])


def main_file(suffix: str, what: str) -> Callable[[str], str]:
    """Checks a main file setting: a plain relative path ending in `suffix`."""

    def check(value: str) -> str:
        parts = value.split("/")
        if not value or any(part in ("", ".", "..") or "\\" in part for part in parts):
            raise ValueError("must be a plain relative file path, without . or .. parts")
        if not value.endswith(suffix):
            raise ValueError(f"must be {what}")
        return value

    return check


def _unique(values: list[str]) -> list[str]:
    if len(values) != len(set(values)):
        raise ValueError("lists a catalog twice")
    return values


CatalogList = Annotated[list[CatalogName], Field(max_length=50), AfterValidator(_unique)]


class PythonParameter(BaseModel):
    """A value each run may set, which the code reads as ternakdata.parameters["name"]. Of
    the types an endpoint's parameters have: a date is YYYY-MM-DD in a run request, and a
    datetime.date in the code."""

    model_config = ConfigDict(extra="forbid")

    name: ParameterName = Field(title="Name")
    type: ParameterType = Field(default=ParameterType.STRING, title="Type")
    default: Annotated[str, Field(max_length=1000)] | None = Field(
        default=None,
        title="Default",
        description="Its value when a run sets none, written as text: 2026-12-31, 12.5, "
        "true. Empty: every run must set one",
    )
    description: Annotated[str, Field(max_length=500)] = Field(default="", title="Description")

    @model_validator(mode="after")
    def _check_default(self) -> Self:
        if self.default is not None:
            try:
                parse_default(self.type, self.default)
            except ValueError as error:
                raise ValueError(f"default of {self.name}: {error}") from None
        return self


class PythonSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    main: Annotated[str, Field(max_length=1024), AfterValidator(main_file(".py", "a .py file"))] = (
        Field(
            default="main.py",
            title="Main file",
            description="The .py file a run runs, as a path in the code",
        )
    )
    reads: CatalogList = Field(
        default=[],
        title="Catalogs it reads",
        description="Catalogs of the project its code reads, besides its own",
    )
    writes: CatalogList = Field(
        default=[],
        title="Catalogs it writes",
        description="Catalogs of the project its code writes, besides its own",
    )
    parameters: list[PythonParameter] = Field(default=[], max_length=20, title="Parameters")

    @model_validator(mode="after")
    def _check(self) -> Self:
        names = [parameter.name for parameter in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError("Two parameters have the same name")
        both = sorted(set(self.reads) & set(self.writes))
        if both:
            raise ValueError(f"{', '.join(both)}: a catalog it writes, it reads too")
        return self


class PythonRunRequest(BaseModel):
    """What one run of a Python transformation is given: values of its parameters."""

    model_config = ConfigDict(extra="forbid")

    parameters: dict[ParameterName, Value] = Field(
        default={},
        max_length=20,
        description='A value for each parameter the run sets, as in {"day": "2026-12-31"}; '
        "the others take their default",
    )


def check_request(settings: PythonSettings, request: PythonRunRequest) -> PythonRunRequest:
    """The request with a value for every parameter: its own, or the default."""
    declared = {parameter.name: parameter for parameter in settings.parameters}
    unknown = sorted(request.parameters.keys() - declared.keys())
    if unknown:
        raise ValueError(f"no parameter named {', '.join(unknown)}")
    values: dict[str, Value] = {}
    for parameter in settings.parameters:
        given = request.parameters.get(parameter.name)
        try:
            if given is not None:
                values[parameter.name] = value_of(parameter.type, given)
            elif parameter.default is not None:
                values[parameter.name] = parse_default(parameter.type, parameter.default)
            else:
                raise ValueError("a value is needed: it has no default")
        except ValueError as error:
            raise ValueError(f"{parameter.name}: {error}") from None
    return PythonRunRequest(parameters=values)


def spec(parts: SpecParts, settings: PythonSettings, request: PythonRunRequest) -> dict[str, Any]:
    """The Python runner's RunSpec (runners/python/src/python_runner/spec.py)."""
    types = {parameter.name: parameter.type for parameter in settings.parameters}
    return {
        "transformation": parts.name,
        "code": parts.code,
        "auth": parts.auth,
        "main": settings.main,
        "spark": parts.spark,
        "parameters": [
            {"name": name, "type": types[name], "value": value}
            for name, value in request.parameters.items()
        ],
    }


def check_main(settings: PythonSettings, main: str) -> str | None:
    if main != settings.main:
        return f"The main file of this Python transformation is {settings.main}"
    return None


def catalogs(settings: PythonSettings) -> Catalogs:
    return Catalogs(reads=frozenset(settings.reads), writes=frozenset(settings.writes))


PYTHON = TransformationKind(
    kind="python",
    title="Python",
    runner="python",
    settings=PythonSettings,
    run_request=PythonRunRequest,
    spec=spec,
    check_main=check_main,
    catalogs=catalogs,
    check_request=check_request,
)
