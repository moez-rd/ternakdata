"""Shared domain types for external data sources (identifiers, REST authentication,
pagination and resource definitions), used across ports, adapters and API schemas."""

import re
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

# A plain SQL identifier, as the runner accepts it for schemas, tables and columns.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]
# Where a value is in a JSON object or response, as dots: "data", "meta.next", "user.id".
JsonPath = Annotated[str, Field(pattern=r"^[A-Za-z0-9_$-]+(\.[A-Za-z0-9_$-]+)*$", max_length=200)]
HttpUrl = Annotated[str, Field(pattern=r"^https?://[^\s/?#]+[^\s]*$", max_length=500)]
HeaderName = Annotated[str, Field(pattern=r"^[A-Za-z0-9!#$%&'*+.^_`|~-]+$", max_length=100)]
HeaderValue = Annotated[str, Field(max_length=1000)]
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
PARENT_FIELD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z_0-9_]*)$")


class NoAuth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["none"] = "none"


class BearerAuth(BaseModel):
    """Authorization: Bearer <secret>."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["bearer"] = "bearer"


class ApiKeyAuth(BaseModel):
    """The secret as a header or a query parameter of every request."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["api_key"] = "api_key"
    name: HeaderName = "X-API-Key"
    location: Literal["header", "query"] = "header"


class BasicAuth(BaseModel):
    """HTTP basic: this user, and the secret as the password."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["basic"] = "basic"
    username: Annotated[str, Field(min_length=1, max_length=200)]


class OAuth2ClientCredentials(BaseModel):
    """A token from `token_url` with this client and the secret as the client secret,
    renewed when it runs out."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["oauth2_client_credentials"] = "oauth2_client_credentials"
    token_url: HttpUrl
    client_id: Annotated[str, Field(min_length=1, max_length=200)]
    scope: Annotated[str, Field(max_length=500)] | None = None


RestAuth = Annotated[
    NoAuth | BearerAuth | ApiKeyAuth | BasicAuth | OAuth2ClientCredentials,
    Field(discriminator="type"),
]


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
    """One endpoint of a REST API, copied into a table of its name in the ingestion's namespace.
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
