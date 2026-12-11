import re
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from ternakdata_connectors.base import Settings, Source
from ternakdata_connectors.types import MODE_DESCRIPTION, Identifier, Mode, unique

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
# {parent.field} in a child resource's path: a top-level field of each row of the parent
# resource. The child's rows get it as the column _<parent>_<field>.
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
PARENT_FIELD = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z_0-9_]*)$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoAuth(Strict):
    type: Literal["none"] = "none"


class BearerAuth(Strict):
    """Authorization: Bearer <secret>."""

    type: Literal["bearer"] = "bearer"


class ApiKeyAuth(Strict):
    """The secret as a header or a query parameter of every request."""

    type: Literal["api_key"] = "api_key"
    name: HeaderName = "X-API-Key"
    location: Literal["header", "query"] = "header"


class BasicAuth(Strict):
    """HTTP basic: this user, and the secret as the password."""

    type: Literal["basic"] = "basic"
    username: Annotated[str, Field(min_length=1, max_length=200)]


class OAuth2ClientCredentials(Strict):
    """A token from `token_url` with this client and the secret as the client secret,
    renewed when it runs out."""

    type: Literal["oauth2_client_credentials"] = "oauth2_client_credentials"
    token_url: HttpUrl
    client_id: Annotated[str, Field(min_length=1, max_length=200)]
    scope: Annotated[str, Field(max_length=500)] | None = None


RestAuth = Annotated[
    NoAuth | BearerAuth | ApiKeyAuth | BasicAuth | OAuth2ClientCredentials,
    Field(discriminator="type"),
]


class RestApiSettings(Settings):
    base_url: HttpUrl = Field(description="Resource paths are under it")
    auth: RestAuth = Field(default_factory=NoAuth)
    headers: dict[HeaderName, HeaderValue] = Field(
        default={}, max_length=20, description="Sent with every request. Not for secrets"
    )
    check_path: UrlPath | None = Field(
        default=None,
        description="A path that answers 2xx when the API can be used, to test the connection",
    )

    def address(self) -> str:
        return self.base_url

    def needs_secret(self) -> bool:
        return self.auth.type != "none"

    def keeps_secret(self, old: Self) -> bool:
        # The same way of signing in, and the same servers it is sent to.
        return (
            self.auth.type == old.auth.type
            and _origin(self.base_url) == _origin(old.base_url)
            and _token_url(self) == _token_url(old)
        )


def _origin(url: str) -> tuple[str, str]:
    """The scheme and host (with port) a URL goes to."""
    parts = urlsplit(url)
    return parts.scheme.lower(), parts.netloc.lower()


def _token_url(settings: RestApiSettings) -> str | None:
    auth = settings.auth
    return auth.token_url if isinstance(auth, OAuth2ClientCredentials) else None


class AutoPaginator(Strict):
    """The runner finds out how the API pages, from its first answer."""

    type: Literal["auto"] = "auto"


class SinglePagePaginator(Strict):
    type: Literal["single_page"] = "single_page"


class JsonLinkPaginator(Strict):
    """The next page's URL is in the body."""

    type: Literal["json_link"] = "json_link"
    next_url_path: JsonPath = "next"


class HeaderLinkPaginator(Strict):
    """The next page's URL is in the Link header (rel="next")."""

    type: Literal["header_link"] = "header_link"


class OffsetPaginator(Strict):
    type: Literal["offset"] = "offset"
    limit: int = Field(default=100, ge=1, le=10_000, description="Rows per page")
    offset_param: QueryName = "offset"
    limit_param: QueryName = "limit"
    total_path: JsonPath | None = Field(
        default=None,
        description="Where the body says how many rows there are. None: stop "
        "at the first empty page",
    )


class PageNumberPaginator(Strict):
    type: Literal["page_number"] = "page_number"
    page_param: QueryName = "page"
    base_page: int = Field(default=1, ge=0, le=1, description="The first page's number")
    total_path: JsonPath | None = Field(
        default=None,
        description="Where the body says how many pages there are. None: stop "
        "at the first empty page",
    )


class CursorPaginator(Strict):
    """The body holds a token for the next page, to send back as a query parameter."""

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


class RestCursor(Strict):
    """How a run asks only for what changed since the last run."""

    field: JsonPath = Field(description="A field of each row that grows, such as updated_at")
    param: QueryName = Field(description="The query parameter to send its last value in")
    initial_value: Annotated[str, Field(min_length=1, max_length=100)] = Field(
        description="Sent on the first run, such as 2026-01-01"
    )


class RestResource(Strict):
    """One endpoint of a REST API, copied into a table of its name in the ingestion's namespace.
    Nested lists in its rows become child tables (orders__items), up to `max_nesting` levels.
    """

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


class RestApiSource(Source):
    items_field: ClassVar[str] = "resources"

    resources: Annotated[list[RestResource], Field(min_length=1, max_length=50)]

    @model_validator(mode="after")
    def _check(self) -> Self:
        unique(self.table_names, "resource")
        by_name = {resource.name: resource for resource in self.resources}
        for resource in self.resources:
            if resource.parent is None:
                continue
            parent = by_name.get(resource.parent[0])
            if parent is None or parent is resource:
                raise ValueError(
                    f"resource {resource.name}: its path names {resource.parent[0]}, which is "
                    "not another resource of the ingestion"
                )
            if parent.parent is not None:
                raise ValueError(
                    f"resource {resource.name}: its parent {parent.name} is a child resource "
                    "itself; one level only"
                )
        return self
