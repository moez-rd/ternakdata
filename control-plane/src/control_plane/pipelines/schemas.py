import re
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from control_plane.pipelines.models import Pipeline
from control_plane.projects.schemas import DisplayName, Slug

# A plain SQL identifier, as the runner accepts it for schemas, tables and columns.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]
# Catalog slugs use underscores, project-style slugs hyphens: take either, check in the service.
Reference = Annotated[str, Field(min_length=1, max_length=40)]
# Where a value is in a JSON object or response, as dots: "data", "meta.next", "user.id".
JsonPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_$-]+(\.[A-Za-z0-9_$-]+)*$", max_length=200)]
SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _relative(path: str) -> str:
    if SCHEME.match(path):
        raise ValueError("a path goes under the base URL, so it has no scheme")
    return path


# A path under a base URL, such as "v1/orders". It cannot leave the API.
UrlPath = Annotated[str, Field(pattern=r"^\S*$", max_length=500), AfterValidator(_relative)]
QueryName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.\[\]-]+$", max_length=100)]
Mode = Literal["replace", "append", "merge"]
MODE_DESCRIPTION = (
    "replace: copy it all each run. append: add rows; with a cursor, only rows past the last "
    "run's cursor. merge: upsert rows by primary key"
)
# {parent.field} in a child resource's path: a top-level field of each row of the parent
# resource. The child's rows get it as the column _<parent>_<field>.
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
PARENT_FIELD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")


class PipelineTable(BaseModel):
    """One PostgreSQL table to copy, into a table of the same name in the pipeline's namespace."""

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    mode: Mode = Field(description=MODE_DESCRIPTION)
    primary_key: list[Identifier] = []
    cursor: Identifier | None = Field(
        default=None, description="A column that grows when a row is added or changed"
    )

    @model_validator(mode="after")
    def _check_mode(self) -> Self:
        # The same rules as the runner's: a pipeline that saves runs.
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"table {self.name}: merge needs a primary_key")
        if self.mode == "merge" and self.cursor is None:
            raise ValueError(f"table {self.name}: merge needs a cursor")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(f"table {self.name}: replace copies everything, so it takes no cursor")
        return self


class AutoPaginator(BaseModel):
    """The runner finds out how the API pages, from its first answer."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["auto"] = "auto"


class SinglePagePaginator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["single_page"] = "single_page"


class JsonLinkPaginator(BaseModel):
    """The next page's URL is in the body."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["json_link"] = "json_link"
    next_url_path: JsonPath = "next"


class HeaderLinkPaginator(BaseModel):
    """The next page's URL is in the Link header (rel="next")."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["header_link"] = "header_link"


class OffsetPaginator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["offset"] = "offset"
    limit: int = Field(default=100, ge=1, le=10_000, description="Rows per page")
    offset_param: QueryName = "offset"
    limit_param: QueryName = "limit"
    total_path: JsonPath | None = Field(
        default=None,
        description="Where the body says how many rows there are. None: stop "
        "at the first empty page",
    )


class PageNumberPaginator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["page_number"] = "page_number"
    page_param: QueryName = "page"
    base_page: int = Field(default=1, ge=0, le=1, description="The first page's number")
    total_path: JsonPath | None = Field(
        default=None,
        description="Where the body says how many pages there are. None: stop "
        "at the first empty page",
    )


class CursorPaginator(BaseModel):
    """The body holds a token for the next page, to send back as a query parameter."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["cursor"] = "cursor"
    cursor_path: JsonPath = "cursors.next"
    cursor_param: QueryName = "cursor"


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


class RestCursor(BaseModel):
    """How a run asks only for what changed since the last run."""

    model_config = ConfigDict(extra="forbid")

    field: JsonPath = Field(description="A field of each row that grows, such as updated_at")
    param: QueryName = Field(description="The query parameter to send its last value in")
    initial_value: Annotated[str, Field(min_length=1, max_length=100)] = Field(
        description="Sent on the first run, such as 2026-01-01"
    )


class RestResource(BaseModel):
    """One endpoint of a REST API, copied into a table of its name in the pipeline's namespace.
    Nested lists in its rows become child tables (orders__items), up to `max_nesting` levels.
    """

    model_config = ConfigDict(extra="forbid")

    name: Identifier
    path: Annotated[UrlPath, Field(min_length=1)] = Field(
        description="Under the connection's base URL. A child resource has its parent's "
        "field in it: orders/{orders.id}/items"
    )
    params: dict[QueryName, Annotated[str, Field(max_length=500)]] = Field(
        default={}, max_length=20, description="Sent with every request"
    )
    data_selector: JsonPath | None = Field(
        default=None, description="Where the rows are in the body. None: found from the body"
    )
    paginator: Paginator = Field(default_factory=AutoPaginator)
    mode: Mode = Field(description=MODE_DESCRIPTION)
    primary_key: list[Identifier] = []
    cursor: RestCursor | None = None
    max_nesting: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Nested lists that become child tables; deeper ones stay as JSON text",
    )

    @property
    def parent(self) -> tuple[str, str] | None:
        """The parent resource and its field, for a child resource."""
        for placeholder in PLACEHOLDER.findall(self.path):
            match = PARENT_FIELD.match(placeholder)
            if match:
                return match.group(1), match.group(2)
        return None

    @model_validator(mode="after")
    def _check(self) -> Self:
        # The same rules as the runner's.
        placeholders = PLACEHOLDER.findall(self.path)
        if len(placeholders) > 1 or any(not PARENT_FIELD.match(p) for p in placeholders):
            raise ValueError(
                f"resource {self.name}: a path takes one {{resource.field}} at most, "
                "such as orders/{orders.id}/items"
            )
        if self.mode == "merge" and not self.primary_key:
            raise ValueError(f"resource {self.name}: merge needs a primary_key")
        if self.mode == "replace" and self.cursor is not None:
            raise ValueError(
                f"resource {self.name}: replace copies everything, so it takes no cursor"
            )
        if self.parent is not None and self.cursor is not None:
            raise ValueError(
                f"resource {self.name}: a child resource is read for each new parent row, "
                "so it takes no cursor"
            )
        if self.cursor is not None and self.cursor.param in self.params:
            raise ValueError(f"resource {self.name}: {self.cursor.param} is the cursor's param")
        return self


class PostgresPipelineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["postgres"] = "postgres"
    db_schema: Identifier = Field(default="public", description="The PostgreSQL schema")
    tables: Annotated[list[PipelineTable], Field(min_length=1, max_length=100)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        _unique([table.name for table in self.tables], "table")
        return self


class RestApiPipelineSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["rest_api"] = "rest_api"
    resources: Annotated[list[RestResource], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        _unique([resource.name for resource in self.resources], "resource")
        by_name = {resource.name: resource for resource in self.resources}
        for resource in self.resources:
            if resource.parent is None:
                continue
            parent = by_name.get(resource.parent[0])
            if parent is None or parent is resource:
                raise ValueError(
                    f"resource {resource.name}: its path names {resource.parent[0]}, which is "
                    "not another resource of the pipeline"
                )
            if parent.parent is not None:
                raise ValueError(
                    f"resource {resource.name}: its parent {parent.name} is a child resource "
                    "itself; one level only"
                )
        return self


PipelineSource = Annotated[
    PostgresPipelineSource | RestApiPipelineSource, Field(discriminator="kind")
]


def _unique(names: list[str], noun: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"each {noun} may be listed once")


class PipelineCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: Slug
    display_name: DisplayName
    connection: Reference = Field(description="Slug of a connection of the project")
    source: PipelineSource = Field(description="What to read, of the connection's kind")
    catalog: Reference = Field(description="Slug of a catalog of the project, to write to")
    namespace: Identifier = Field(description="Created on the first run if it does not exist")


class PipelineUpdate(BaseModel):
    """Only what is given changes. A new namespace or catalog starts over: the first run
    there copies everything again. A connection of another kind needs a new source."""

    model_config = ConfigDict(extra="forbid")

    display_name: DisplayName | None = None
    connection: Reference | None = None
    source: PipelineSource | None = None
    catalog: Reference | None = None
    namespace: Identifier | None = None


_PIPELINE_SOURCE: TypeAdapter[PipelineSource] = TypeAdapter(PipelineSource)


class PipelineRead(BaseModel):
    id: UUID
    slug: str
    display_name: str
    connection: str
    source: PipelineSource
    catalog: str
    namespace: str
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, pipeline: Pipeline) -> Self:
        return cls(
            id=pipeline.id,
            slug=pipeline.slug,
            display_name=pipeline.display_name,
            connection=pipeline.connection.slug,
            source=_PIPELINE_SOURCE.validate_python(pipeline.source),
            catalog=pipeline.catalog.slug,
            namespace=pipeline.namespace,
            created_at=pipeline.created_at,
            updated_at=pipeline.updated_at,
        )
