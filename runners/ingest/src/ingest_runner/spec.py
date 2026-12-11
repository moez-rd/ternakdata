"""What a run is given (RunSpec, on stdin) and what it answers (RunResult, on stdout).

The contract with the orchestrator, which starts one runner process per run with the
spec the control plane made.
Everything a run needs is in the spec, secrets included: the runner reads no
configuration of its own, and keeps nothing between runs.
"""

import re
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

# A plain SQL identifier: what the control plane lets users pick, and what dlt and
# Iceberg keep as it is.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]
# Where a value is in a JSON object, as dots: "data", "meta.next".
JsonPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_$-]+(\.[A-Za-z0-9_$-]+)*$", max_length=200)]
Mode = Literal["replace", "append", "merge"]
# {parent.field} in a child resource's path: a top-level field of the parent's rows.
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
PARENT_FIELD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TableSpec(Strict):
    """One table to copy, and how its rows land in the target table of the same name."""

    name: Identifier
    # replace: the target becomes a copy of the source table.
    # append: rows are added; with a cursor, only rows past the last run's cursor.
    # merge: rows past the cursor are upserted by primary key.
    mode: Mode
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
    tables: list[TableSpec] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_tables(self) -> Self:
        _unique([table.name for table in self.tables], "table")
        return self

    @property
    def names(self) -> list[str]:
        return [table.name for table in self.tables]


class NoAuth(Strict):
    type: Literal["none"] = "none"


class BearerAuth(Strict):
    type: Literal["bearer"]


class ApiKeyAuth(Strict):
    type: Literal["api_key"]
    name: str
    location: Literal["header", "query"]


class BasicAuth(Strict):
    type: Literal["basic"]
    username: str


class OAuth2ClientCredentials(Strict):
    type: Literal["oauth2_client_credentials"]
    token_url: str
    client_id: str
    scope: str | None = None


Auth = Annotated[
    NoAuth | BearerAuth | ApiKeyAuth | BasicAuth | OAuth2ClientCredentials,
    Field(discriminator="type"),
]


class AutoPaginator(Strict):
    type: Literal["auto"] = "auto"


class SinglePagePaginator(Strict):
    type: Literal["single_page"]


class JsonLinkPaginator(Strict):
    type: Literal["json_link"]
    next_url_path: JsonPath


class HeaderLinkPaginator(Strict):
    type: Literal["header_link"]


class OffsetPaginator(Strict):
    type: Literal["offset"]
    limit: int = Field(ge=1)
    offset_param: str
    limit_param: str
    # None: stop at the first empty page.
    total_path: JsonPath | None


class PageNumberPaginator(Strict):
    type: Literal["page_number"]
    page_param: str
    base_page: int = Field(ge=0, le=1)
    # None: stop at the first empty page.
    total_path: JsonPath | None


class CursorPaginator(Strict):
    type: Literal["cursor"]
    cursor_path: JsonPath
    cursor_param: str


Paginator = Annotated[
    AutoPaginator
    | SinglePagePaginator
    | JsonLinkPaginator
    | HeaderLinkPaginator
    | OffsetPaginator
    | PageNumberPaginator
    | CursorPaginator,
    Field(discriminator="type"),
]


class RestCursor(Strict):
    # A field of each row that grows, and the query parameter its last value goes in.
    field: JsonPath
    param: str
    initial_value: str


class RestResource(Strict):
    """One endpoint, copied into the target table of its name."""

    name: Identifier
    # Under the base URL. A child resource has {parent.field} in it.
    path: str
    params: dict[str, str] = {}
    # Where the rows are in the body. None: dlt finds them.
    data_selector: JsonPath | None = None
    paginator: Paginator = AutoPaginator()
    mode: Mode
    primary_key: list[Identifier] = []
    cursor: RestCursor | None = None
    # Nested lists that become child tables; deeper ones stay as JSON text.
    max_nesting: int = Field(default=1, ge=0, le=3)

    @property
    def parent(self) -> tuple[str, str] | None:
        for placeholder in PLACEHOLDER.findall(self.path):
            match = PARENT_FIELD.match(placeholder)
            if match:
                return match.group(1), match.group(2)
        return None

    @model_validator(mode="after")
    def _check(self) -> Self:
        placeholders = PLACEHOLDER.findall(self.path)
        if len(placeholders) > 1 or any(not PARENT_FIELD.match(p) for p in placeholders):
            raise ValueError(f"resource {self.name}: a path takes one {{resource.field}} at most")
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"resource {self.name}: merge needs a primary_key")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(f"resource {self.name}: replace takes no cursor")
        if self.parent is not None and self.cursor is not None:
            raise ValueError(f"resource {self.name}: a child resource takes no cursor")
        return self


class RestApiSource(Strict):
    kind: Literal["rest_api"]
    base_url: str
    auth: Auth = NoAuth()
    # The token, API key, password or client secret, as auth says.
    secret: SecretStr | None = None
    headers: dict[str, str] = {}
    # Whether requests may go to private addresses (loopback, private networks).
    allow_private: bool = False
    resources: list[RestResource] = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.auth.type != "none" and self.secret is None:
            raise ValueError(f"auth {self.auth.type} needs a secret")
        _unique(self.names, "resource")
        by_name = {resource.name: resource for resource in self.resources}
        for resource in self.resources:
            if resource.parent is None:
                continue
            parent = by_name.get(resource.parent[0])
            if parent is None or parent is resource or parent.parent is not None:
                raise ValueError(
                    f"resource {resource.name}: {resource.parent[0]} is not a top-level "
                    "resource of the source"
                )
        return self

    @property
    def names(self) -> list[str]:
        return [resource.name for resource in self.resources]


Source = Annotated[PostgresSource | RestApiSource, Field(discriminator="kind")]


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
    # name, so it must stay the same for every run of one ingestion.
    ingestion: Identifier
    source: Source
    # Copy only these of the source's tables or resources. None: all of them.
    select: list[str] | None = None
    target: Target
    storage: Storage
    # Start the selected tables over: empty them, forget their cursors, and copy every row
    # again. The others keep theirs.
    full_refresh: bool = False

    @model_validator(mode="after")
    def _check_select(self) -> Self:
        if self.select is not None:
            unknown = sorted(set(self.select) - set(self.source.names))
            if unknown or not self.select:
                raise ValueError(f"select names what the source does not have: {unknown}")
        return self

    @property
    def names(self) -> list[str]:
        """The tables this run writes, as the source names them."""
        return self.select if self.select is not None else self.source.names


def _unique(names: list[str], noun: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"each {noun} may be listed once")


class TableResult(Strict):
    name: str
    # Rows written in this run: all of them for replace, only new or changed ones otherwise.
    rows: int


class RunResult(Strict):
    status: Literal["succeeded", "failed"]
    tables: list[TableResult] = []
    # Why the run failed, safe to show to users: secrets from the spec are removed.
    error: str | None = None
