"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts the runner in a container of its own
for each run, with the spec the control plane made. Everything a run needs is in the
spec, secrets included: the runner reads no configuration of its own, and keeps nothing
between runs.
"""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationInfo,
    field_validator,
    model_validator,
)

# A plain SQL identifier: catalog and namespace names as the control plane allows them.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _file_path(value: str) -> str:
    parts = value.split("/")
    if not value or any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError("must be a plain relative file path, without . or .. parts")
    return value


def _main_file(value: str) -> str:
    if not _file_path(value).endswith((".py", ".ipynb")):
        raise ValueError("must be a .py file or a notebook (.ipynb)")
    return value


def is_notebook(main: str) -> bool:
    return main.endswith(".ipynb")


class GitCode(Strict):
    """Code in a Git repository: one branch or tag of it."""

    kind: Literal["git"]
    # https:// or http:// for a Git server. file:// (a repository in the container) is
    # for tests: the control plane gives only Git servers.
    url: Annotated[str, Field(pattern=r"^(https?|file)://\S+$", max_length=500)]
    # A branch or a tag. Never starts with "-", so git cannot take it for an option.
    ref: Annotated[str, Field(pattern=r"^[A-Za-z0-9._][A-Za-z0-9._/-]*$", max_length=255)] = "main"
    # HTTP basic authentication, for a private repository: an access token as the password.
    # Most Git servers accept any user name with a token.
    username: str | None = None
    token: SecretStr | None = None


class WorkspaceCode(Strict):
    """Code published from a workspace: one version of a folder's files."""

    kind: Literal["workspace"]
    version: int = Field(ge=1)
    # Text, by path relative to the folder. The control plane caps a version's size.
    files: dict[Annotated[str, Field(max_length=1024), AfterValidator(_file_path)], str] = Field(
        min_length=1
    )


Code = Annotated[GitCode | WorkspaceCode, Field(discriminator="kind")]


class RunAuth(Strict):
    """The run token, for the catalog server, the volume signer and the run's output:
    short-lived, so it is renewed while the run lasts (python_runner.tokens). It reaches every
    catalog of the project, to read and to write."""

    token: SecretStr
    # The control plane's token exchange (RFC 8693), as the run reaches it: trades
    # a valid run token for a new one.
    exchange_url: str


class SparkCatalog(Strict):
    """An Iceberg catalog on the Iceberg REST catalog server (Lakekeeper), as Spark names
    it in SQL, and as the run reaches the catalog server."""

    name: Identifier
    uri: str
    # Lakekeeper names a warehouse by its project: "<project id>/<catalog>".
    warehouse: str


class Spark(Strict):
    """The catalogs of the run's own Spark (python_runner.local_spark), which starts in
    its container the first time the code asks for it."""

    # The catalogs the code may name. None: the code has Spark all the same.
    catalogs: list[SparkCatalog]
    # The control plane's volume signer, as the run reaches it: volume:// files are
    # signed there, with the run token.
    volume_signer_uri: str
    # Where tables named without a catalog, or without a namespace, are: both or neither.
    # Without them, such a name is refused.
    default_catalog: Identifier | None = None
    default_namespace: Identifier | None = None

    @model_validator(mode="after")
    def _check_catalogs(self) -> Self:
        names = [catalog.name for catalog in self.catalogs]
        if len(names) != len(set(names)):
            raise ValueError("each catalog may be listed once")
        if (self.default_catalog is None) != (self.default_namespace is None):
            raise ValueError("default_catalog and default_namespace go together")
        if self.default_catalog is not None and self.default_catalog not in names:
            raise ValueError(f"default_catalog {self.default_catalog} is not in catalogs")
        return self


ParameterType = Literal["string", "integer", "number", "boolean", "date"]
Value = StrictBool | StrictInt | StrictFloat | StrictStr


class Parameter(Strict):
    """One parameter of the run, with its value: given, or its default."""

    name: Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]
    type: ParameterType
    # A date is YYYY-MM-DD.
    value: Value

    @model_validator(mode="after")
    def _check_value(self) -> Self:
        if _typed(self.type, self.value) is None:
            raise ValueError(f"{self.name} is not a {self.type}")
        return self

    def python_value(self) -> bool | int | float | str | date:
        """The value as the code gets it."""
        typed = _typed(self.type, self.value)
        assert typed is not None, "checked when the spec was read"
        return typed


def _typed(kind: ParameterType, value: Value) -> bool | int | float | str | date | None:
    """`value` as the code gets it, or None when it is not of type `kind`."""
    number = isinstance(value, int | float) and not isinstance(value, bool)
    match kind:
        case "string" if isinstance(value, str):
            return value
        case "integer" if number and isinstance(value, int):
            return value
        case "number" if number:
            return value
        case "boolean" if isinstance(value, bool):
            return value
        case "date" if isinstance(value, str) and len(value) == 10:
            try:
                return date.fromisoformat(value)
            except ValueError:
                return None
    return None


def _unique_names(parameters: list[Parameter]) -> list[Parameter]:
    names = [parameter.name for parameter in parameters]
    if len(names) != len(set(names)):
        raise ValueError("each parameter may be listed once")
    return parameters


Parameters = Annotated[list[Parameter], Field(max_length=20), AfterValidator(_unique_names)]


class RunSpec(Strict):
    # Names what the run is of, such as transformation_<id>.
    target: Identifier
    # Where the code is. Each code source has its own `kind`.
    code: Code
    # The .py file or the notebook the run runs, as a path in the code.
    main: Annotated[str, Field(max_length=1024), AfterValidator(_main_file)]
    auth: RunAuth
    spark: Spark
    parameters: Parameters = []
    # Where a notebook's run keeps the executed notebook: the control plane's run outputs
    # endpoint, as the run reaches it. A notebook needs one.
    output_uri: Annotated[str, Field(pattern=r"^https?://\S+$", max_length=500)] | None = Field(
        default=None, validate_default=True
    )

    @field_validator("output_uri")
    @classmethod
    def _check_output(cls, value: str | None, info: ValidationInfo) -> str | None:
        if value is None and is_notebook(info.data.get("main", "")):
            raise ValueError("a notebook needs one")
        return value


class RunContext(Strict):
    """What the runner gives the process that runs the main file (python_runner.execute):
    the spec without its code, which may hold a secret the code must not see."""

    auth: RunAuth
    spark: Spark
    parameters: Parameters = []
    output_uri: str | None = None


class PythonResult(Strict):
    """What a run reports as its `result`, failed or not."""

    # The commit the run used, once the repository was checked out: Git code only.
    commit: str | None = None


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    # The orchestrator keeps it as given; the control plane reads it.
    result: PythonResult | None = None
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
