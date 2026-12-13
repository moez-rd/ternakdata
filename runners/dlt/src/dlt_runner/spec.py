"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts one runner process per run with the
spec the control plane made.
Everything a run needs is in the spec, secrets included: the runner reads no
configuration of its own, and keeps nothing between runs.
"""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, SecretStr, TypeAdapter, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.registry import variants
from ternakdata_connectors.types import Identifier


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class CatalogAuth(Strict):
    """A run token for the catalog server: short-lived, so the runner renews it while the
    run lasts (dlt_runner.tokens)."""

    token: SecretStr
    # The control plane's token exchange (RFC 8693): trades a valid run token for a new one.
    exchange_url: str


class Target(Strict):
    """The Iceberg catalog to write to, on the Iceberg REST catalog server (Lakekeeper)."""

    catalog_uri: str
    # Lakekeeper names a warehouse by its project: "<project id>/<catalog slug>".
    warehouse: str
    namespace: Identifier
    # The catalog's bucket. dlt keeps its own state files there too, beside the tables.
    bucket: str
    auth: CatalogAuth


class Storage(Strict):
    """Direct access to the object storage, for dlt's own files (its state and load
    records). Table data goes through the catalog server instead (remote signing). The keys
    are temporary and reach only <bucket>/<namespace>/."""

    endpoint: str
    region: str = "us-east-1"
    access_key: str
    secret_key: SecretStr
    session_token: SecretStr


class RunSpec(Strict):
    # Names the dlt pipeline. Its state (the cursors) is kept in the target under this
    # name, so it must stay the same for every run of one ingestion.
    ingestion: Identifier
    # The connector, from ternakdata_connectors.registry. Says what settings and source are.
    kind: str
    # The connection's settings and secret.
    settings: Settings
    secret: SecretStr | None = None
    # What to read: tables, resources, ... Each becomes a table.
    source: Source
    # Whether requests may go to private addresses (loopback, private networks).
    allow_private: bool = False
    # Copy only these of the source's tables. None: all of them.
    select: list[str] | None = None
    target: Target
    storage: Storage
    # Start the selected tables over: empty them, forget their cursors, and copy every row
    # again. The others keep theirs.
    full_refresh: bool = False

    @model_validator(mode="after")
    def _check_select(self) -> Self:
        if self.settings.needs_secret() and self.secret is None:
            raise ValueError("these settings need a secret")
        if self.select is not None:
            unknown = sorted(set(self.select) - set(self.source.table_names))
            if unknown or not self.select:
                raise ValueError(f"select names what the source does not have: {unknown}")
        return self

    @property
    def names(self) -> list[str]:
        """The tables this run writes, as the source names them."""
        return self.select if self.select is not None else self.source.table_names


# A RunSpec of one connector: PostgresRunSpec, RestApiRunSpec, ... told apart by kind.
_RUN_SPEC: TypeAdapter[Any] = TypeAdapter(
    variants(
        lambda connector: RunSpec,
        "RunSpec",
        lambda connector: {
            "settings": (connector.settings, ...),
            "source": (connector.source, ...),
        },
    )
)


def parse_spec(text: str) -> RunSpec:
    """Raises ValidationError when the spec is not valid."""
    return _RUN_SPEC.validate_json(text)


class TableResult(Strict):
    name: str
    # Rows written in this run: all of them for replace, only new or changed ones otherwise.
    rows: int


class IngestResult(Strict):
    """What a succeeded run reports as its `result`."""

    tables: list[TableResult]


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    # The orchestrator keeps it as given; the control plane reads it.
    result: IngestResult | None = None
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
