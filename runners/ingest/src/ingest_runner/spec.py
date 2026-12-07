"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts one runner process per run with the
spec the control plane made.
Everything a run needs is in the spec, secrets included: the runner reads no
configuration of its own, and keeps nothing between runs.
"""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

# A plain SQL identifier: what the control plane lets users pick, and what dlt and
# Iceberg keep as it is.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PostgresSource(Strict):
    kind: Literal["postgres"] = "postgres"
    host: str
    port: int = Field(default=5432, ge=1, le=65535)
    database: str
    user: str
    password: SecretStr
    sslmode: Literal["disable", "allow", "prefer", "require", "verify-ca", "verify-full"] = "prefer"
    # The PostgreSQL schema the tables are in.
    db_schema: Identifier = "public"


class TableSpec(Strict):
    """One table to copy, and how its rows land in the target table of the same name."""

    name: Identifier
    # replace: the target becomes a copy of the source table.
    # append: rows are added; with a cursor, only rows past the last run's cursor.
    # merge: rows past the cursor are upserted by primary key.
    mode: Literal["replace", "append", "merge"]
    primary_key: list[Identifier] = []
    # A column that grows when a row is added or changed, such as updated_at.
    cursor: Identifier | None = None

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"table {self.name}: merge needs a primary_key")
        if self.mode == "merge" and self.cursor is None:
            raise ValueError(f"table {self.name}: merge needs a cursor")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(f"table {self.name}: replace copies everything, so it takes no cursor")
        return self


class CatalogAuth(Strict):
    """OAuth2 client credentials for the catalog server. The runner renews the token itself,
    so a run may last longer than one token."""

    token_url: str
    client_id: str
    client_secret: SecretStr
    scope: str | None = None


class Target(Strict):
    """The Iceberg catalog to write to, on the Iceberg REST catalog server (Lakekeeper)."""

    catalog_uri: str
    # Lakekeeper names a warehouse by its project: "<project id>/<catalog slug>".
    warehouse: str
    namespace: Identifier
    # The catalog's bucket. dlt keeps its own state files there too, beside the tables.
    bucket: str
    # None when the catalog server needs no authentication.
    auth: CatalogAuth | None = None


class Storage(Strict):
    """Direct access to the object storage, for dlt's state files. Table data goes through
    the catalog server instead (remote signing)."""

    endpoint: str
    region: str = "us-east-1"
    access_key: str
    secret_key: SecretStr


class RunSpec(Strict):
    # Names the dlt pipeline. Its state (the cursors) is kept in the target under this
    # name, so it must stay the same for every run of one pipeline.
    pipeline: Identifier
    source: PostgresSource
    tables: list[TableSpec] = Field(min_length=1)
    target: Target
    storage: Storage
    # Start the tables over: empty them, forget their cursors, and copy every row again.
    # Only the tables of this spec; the others keep theirs.
    full_refresh: bool = False

    @model_validator(mode="after")
    def _unique_tables(self) -> Self:
        names = [table.name for table in self.tables]
        if len(names) != len(set(names)):
            raise ValueError("each table may be listed once")
        return self


class TableResult(Strict):
    name: str
    # Rows written in this run: all of them for replace, only new or changed ones otherwise.
    rows: int


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    tables: list[TableResult] = []
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
