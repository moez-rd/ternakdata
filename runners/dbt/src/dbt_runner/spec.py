"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts the runner in a container of its own
for each run, with the spec the control plane made.
Everything a run needs is in the spec, secrets included: the runner reads no
configuration of its own, and keeps nothing between runs.
"""

from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    model_validator,
)

# A plain SQL identifier: catalog and namespace names as the control plane allows them.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]

# A dbt node selector: "fct_sales", "+fct_sales", "tag:nightly", "path:models/mart",
# "a,b" (both). One word, never starting with "-", which dbt would read as an option.
Selector = Annotated[
    str, Field(pattern=r"^[A-Za-z0-9_.:/+*@,=][A-Za-z0-9_.:/+*@,=-]*$", max_length=200)
]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _plain_path(value: str) -> str:
    parts = value.strip("/").split("/") if value.strip("/") else []
    if any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError("must be a plain relative path, without . or .. parts")
    return "/".join(parts)


def _file_path(value: str) -> str:
    if value != _plain_path(value) or not value:
        raise ValueError("must be a plain relative file path, without . or .. parts")
    return value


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
    """The run token, for the catalog server and the volume signer: short-lived, so it is
    renewed while the run lasts, by Spark for a catalog it has loaded and by the runner for
    one it has not (dbt_runner.tokens). It reaches every catalog of the project, to read and
    to write."""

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
    """The catalogs of the run's own Spark (dbt_runner.local_spark), which the runner
    starts in its container."""

    # The catalogs the run's SQL may name; sources in another than the default one are
    # written in full.
    catalogs: list[SparkCatalog] = Field(min_length=1)
    # The control plane's volume signer, as the run reaches it: Spark's volume://
    # file system asks it, with the run token, to sign each request for its files.
    volume_signer_uri: str
    # Where models are written: the catalog of names without one (dbt's "database") and
    # the namespace of models without a schema of their own (dbt's target schema).
    default_catalog: Identifier
    default_namespace: Identifier

    @model_validator(mode="after")
    def _check_catalogs(self) -> Self:
        names = [catalog.name for catalog in self.catalogs]
        if len(names) != len(set(names)):
            raise ValueError("each catalog may be listed once")
        if self.default_catalog not in names:
            raise ValueError(f"default_catalog {self.default_catalog} is not in catalogs")
        return self


class RunSpec(Strict):
    # Names the transformation in logs.
    transformation: Identifier
    # Where the code is. Each code source has its own `kind`.
    code: Code
    auth: RunAuth
    # The folder of the code that holds dbt_project.yml; empty for its root.
    project_dir: Annotated[str, Field(max_length=255), AfterValidator(_plain_path)] = ""
    spark: Spark
    # The dbt command: build runs and tests every model in order; run skips the tests.
    command: Literal["build", "run", "test"] = "build"
    # Which nodes, as dbt's --select and --exclude take them. Empty: every node.
    select: list[Selector] = Field(default=[], max_length=50)
    exclude: list[Selector] = Field(default=[], max_length=50)
    # Rebuild incremental models from scratch (build and run).
    full_refresh: bool = False

    @model_validator(mode="after")
    def _check_full_refresh(self) -> Self:
        if self.full_refresh and self.command == "test":
            raise ValueError("full_refresh does not apply to the test command")
        return self

    def dbt_args(self) -> list[str]:
        """The command and its selection, as dbt's command line takes them."""
        args: list[str] = [self.command]
        if self.select:
            args += ["--select", " ".join(self.select)]
        if self.exclude:
            args += ["--exclude", " ".join(self.exclude)]
        if self.full_refresh:
            args.append("--full-refresh")
        return args


class NodeResult(Strict):
    """How one dbt node (a model, test, seed or snapshot) went."""

    name: str
    kind: str
    status: Literal["success", "warn", "error", "skipped"]
    seconds: float
    # Why it failed, warned or was skipped.
    message: str | None = None
    # The table or view a model wrote, as catalog.namespace.name.
    relation: str | None = None


class DbtResult(Strict):
    """What a run reports as its `result`, failed or not."""

    # The commit the run used, once the repository was checked out: Git code only.
    commit: str | None = None
    nodes: list[NodeResult] = []


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    # The orchestrator keeps it as given; the control plane reads it.
    result: DbtResult | None = None
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
