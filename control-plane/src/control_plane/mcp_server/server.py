"""MCP server: lets AI agents explore projects, catalogs, namespaces and tables, query
the data, call query endpoints, and refresh data by running ingestions.

Served at /mcp on the control plane's port (Streamable HTTP). The tools call the same
services as the REST API, as their caller: an agent sees only the projects its identity
is a member of, and the collections given to it. Only run_ingestion changes anything.
With an IdP configured, every request needs a token: an agent's, from the authorization
server (oauth/), or a service account's `tdk_` token (see `CallerGuard`).
"""

from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import AbstractAsyncContextManager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Annotated, Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from control_plane.auth.authenticator import Authenticator, UnauthenticatedError
from control_plane.auth.principal import Principal
from control_plane.catalogs.schemas import TableDescription
from control_plane.catalogs.service import CatalogService
from control_plane.errors import AppError
from control_plane.grants.schemas import MissingGrantRead
from control_plane.ids import NamedRef, ShortId, short_id
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.schemas import IngestionSource, source_of, target_of
from control_plane.ingestions.service import IngestionService
from control_plane.oauth.protocol import RESOURCE_METADATA_PATH, base_url, mcp_url
from control_plane.oauth.tokens import SCOPE
from control_plane.ports import QueryResult
from control_plane.projects.models import Project
from control_plane.projects.service import ProjectService
from control_plane.queries.schemas import MAX_ROWS
from control_plane.queries.service import QueryService
from control_plane.runs.schemas import IngestionResultRead, RunRead, TableRowsRead
from control_plane.sharing.models import Collection
from control_plane.sharing.objects.query_endpoint import EndpointParameter, EndpointRead
from control_plane.sharing.service import SharingService

INSTRUCTIONS = """\
Ternakdata is a lakehouse. Data is organised as Project > Catalog > Namespace > Table.
A project groups catalogs. A catalog is what Spark SQL calls a catalog: a table is
addressed as catalog.namespace.table, and namespaces can be nested (catalog.a.b.table).
A catalog is identified by its name in SQL (sql_name); projects, collections, endpoints
and ingestions by their id. Names are for people: show those, not ids.

Start with list_projects, then list_catalogs, list_namespaces and list_tables to find
data, and describe_table for a table's columns, partitioning and latest snapshot.
run_query runs one Spark SQL query on a project's catalogs.

A query endpoint is a fixed query of a project with named parameters: call_endpoint runs it
with values for them. list_endpoints shows those of a project you are a member of. A
collection is a set of them that a project gives to people and service accounts outside it,
its consumers. list_shared_with_me shows the collections given to you, list_collections
those of a project you are a member of. To read data of a project you are not a member of,
collections are the only way.

An ingestion copies tables from a source database into a namespace of a catalog.
list_ingestions shows them; run_ingestion queues a run, which the orchestrator starts:
follow it with list_runs until its status is succeeded, failed or cancelled. No tool changes
settings, ingestions, endpoints, collections or connections.
"""

# Tools that only read, and only from this platform.
READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
# Refreshes tables an ingestion writes: adds or replaces rows, never deletes a table.
RUNS_INGESTION = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)


@dataclass(frozen=True)
class Services:
    projects: ProjectService
    catalogs: CatalogService
    queries: QueryService
    ingestions: IngestionService
    sharing: SharingService


# Opens the services for one tool call, acting as the caller, with their own database session.
OpenServices = Callable[[Principal], AbstractAsyncContextManager[Services]]
# Who is calling a tool.
Caller = Callable[[Context], Principal]

ProjectId = Annotated[str, Field(description="Project id, from list_projects")]
CatalogName = Annotated[str, Field(description="The catalog's sql_name, from list_catalogs")]
IngestionId = Annotated[str, Field(description="Ingestion id, from list_ingestions")]
EndpointId = Annotated[
    str, Field(description="Endpoint id, from list_endpoints or list_shared_with_me")
]
NamespacePath = Annotated[
    list[str],
    Field(
        description='Namespace as a list of levels: ["sales"] for sales, '
        '["sales", "bronze"] for sales.bronze',
        min_length=1,
    ),
]


class ProjectSummary(BaseModel):
    id: ShortId
    display_name: str
    status: str


class CatalogSummary(BaseModel):
    display_name: str
    sql_name: str = Field(description="Its name in SQL, and in these tools")
    status: str = Field(description="Only active catalogs can be explored")
    status_message: str | None


class ResultColumn(BaseModel):
    name: str
    type: str = Field(description="Spark SQL type")


class QueryOutput(BaseModel):
    columns: list[ResultColumn]
    rows: list[list[Any]] = Field(
        description="Values by column position. Decimals, dates and times are strings, "
        "binary values base64."
    )
    truncated: bool = Field(description="True when there were more rows than max_rows")


MISSING_GRANTS = (
    "What the service account it runs as lacks. Not empty: it fails until an owner of the "
    "project gives that, which no tool here can"
)


class EndpointSummary(BaseModel):
    id: ShortId
    display_name: str
    description: str
    parameters: list[EndpointParameter] = Field(
        description="What to give call_endpoint. A parameter without a default is required"
    )
    max_rows: int = Field(description="The most rows one call returns")


class ProjectEndpointSummary(EndpointSummary):
    """As the project's members see it. Consumers are not told what it lacks."""

    missing_grants: list[str] = Field(description=MISSING_GRANTS)


class CollectionSummary(BaseModel):
    project: NamedRef = Field(description="The project that gives it")
    id: ShortId
    display_name: str
    description: str
    endpoints: list[EndpointSummary]


class IngestionSummary(BaseModel):
    id: ShortId
    display_name: str
    connection: str | None = Field(
        description="Name of the connection it reads with. None: it reads files of source.volume"
    )
    source: IngestionSource = Field(
        description="What it reads: tables, a REST API's resources, files"
    )
    target: str = Field(
        description="catalog.namespace the tables are written to, in SQL, or the volume "
        "folder files are copied into"
    )
    missing_grants: list[str] = Field(description=MISSING_GRANTS)


class RunSummary(BaseModel):
    id: str
    status: str = Field(description="queued, running, succeeded or failed")
    details_visible: bool = Field(
        description="False: you may not use the service account it runs as, so tables and error "
        "are left out, whatever happened, but for an error that only names a missing grant"
    )
    tables: list[TableRowsRead] | None = Field(description="Rows written, once succeeded")
    error: str | None
    created_at: datetime
    finished_at: datetime | None


def caller_from_request(ctx: Context) -> Principal:
    """The caller, as `CallerGuard` left it on the HTTP request."""
    request = ctx.request_context.request
    principal = request.scope.get("state", {}).get("principal") if request is not None else None
    if not isinstance(principal, Principal):
        raise ToolError("Not authenticated")
    return principal


def create_mcp_server(
    open_services: OpenServices, caller: Caller = caller_from_request
) -> MCPServer:
    server = MCPServer(name="ternakdata", title="Ternakdata", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    async def list_projects(ctx: Context) -> list[ProjectSummary]:
        """List the projects you are a member of."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                projects = await services.projects.list()
        return [ProjectSummary.model_validate(p, from_attributes=True) for p in projects]

    @server.tool(annotations=READ_ONLY)
    async def list_catalogs(project: ProjectId, ctx: Context) -> list[CatalogSummary]:
        """List the catalogs of a project that you may read, or may read something in."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                catalogs = await services.catalogs.list(project)
        return [CatalogSummary.model_validate(c, from_attributes=True) for c in catalogs]

    @server.tool(annotations=READ_ONLY)
    async def list_namespaces(
        project: ProjectId,
        catalog: CatalogName,
        parent: Annotated[
            list[str] | None,
            Field(description="List the namespaces inside this one; omit for the top level"),
        ] = None,
        *,
        ctx: Context,
    ) -> list[list[str]]:
        """List the namespaces directly inside a catalog, or inside the parent namespace, that
        you may read, or may read something in."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                namespaces = await services.catalogs.list_namespaces(
                    project, catalog, tuple(parent or ())
                )
        return [list(namespace) for namespace in namespaces]

    @server.tool(annotations=READ_ONLY)
    async def list_tables(
        project: ProjectId, catalog: CatalogName, namespace: NamespacePath, ctx: Context
    ) -> list[str]:
        """List the tables in a namespace (not in its child namespaces) that you may read."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                tables = await services.catalogs.list_tables(project, catalog, tuple(namespace))
        return list(tables)

    @server.tool(annotations=READ_ONLY)
    async def describe_table(
        project: ProjectId,
        catalog: CatalogName,
        namespace: NamespacePath,
        table: Annotated[str, Field(description="Table name, from list_tables")],
        ctx: Context,
    ) -> TableDescription:
        """Describe a table: its columns, partitioning and latest snapshot."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                found = await services.catalogs.describe_table(
                    project, catalog, tuple(namespace), table
                )
        return TableDescription.of(catalog, found)

    @server.tool(annotations=READ_ONLY)
    async def run_query(
        project: ProjectId,
        sql: Annotated[
            str,
            Field(
                description="One Spark SQL query (SELECT, or WITH ... SELECT). Name tables "
                "in full: catalog.namespace.table, with catalogs of this project"
            ),
        ],
        max_rows: Annotated[int, Field(ge=1, le=MAX_ROWS, description="Rows to return")] = 100,
        *,
        ctx: Context,
    ) -> QueryOutput:
        """Run a read-only SQL query on a project's catalogs and return its first rows."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                result = await services.queries.run(project, sql, max_rows)
        return _output(result)

    @server.tool(annotations=READ_ONLY)
    async def list_shared_with_me(ctx: Context) -> list[CollectionSummary]:
        """List the collections given to you, in projects you may not be a member of, with
        their query endpoints."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                shared = await services.sharing.shared()
        return [CollectionSummary.model_validate(c.model_dump()) for c in shared]

    @server.tool(annotations=READ_ONLY)
    async def list_endpoints(project: ProjectId, ctx: Context) -> list[ProjectEndpointSummary]:
        """List the query endpoints of a project you are a member of."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                endpoints = await services.sharing.list_endpoints(project)
        return [
            ProjectEndpointSummary(
                **dict(_endpoint(e)), missing_grants=[grant.message for grant in e.missing_grants]
            )
            for e in endpoints
        ]

    @server.tool(annotations=READ_ONLY)
    async def list_collections(project: ProjectId, ctx: Context) -> list[CollectionSummary]:
        """List the collections of a project you are a member of, with their query endpoints."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                found = await services.projects.get(project)
                collections = await services.sharing.list_collections(project)
                endpoints = await services.sharing.list_endpoints(project)
        return [_collection(found, c, endpoints) for c in collections]

    @server.tool(annotations=READ_ONLY)
    async def call_endpoint(
        project: ProjectId,
        endpoint: EndpointId,
        parameters: Annotated[
            dict[str, str | int | float | bool] | None,
            Field(
                description="A value for each parameter, by name: a string, number or "
                "boolean, and a date as YYYY-MM-DD. Omit those with a default to use it"
            ),
        ] = None,
        max_rows: Annotated[
            int | None,
            Field(ge=1, le=MAX_ROWS, description="Rows to return, at most the endpoint's max"),
        ] = None,
        *,
        ctx: Context,
    ) -> QueryOutput:
        """Call a query endpoint: run its query with your values for its parameters, and
        return its first rows. In a project you are not a member of, a collection given to you
        must hold it and enable HTTP."""
        values = [(name, _text(value)) for name, value in (parameters or {}).items()]
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                result = await services.sharing.call(
                    project, endpoint, values, max_rows, protocol="http"
                )
        return _output(result)

    @server.tool(annotations=READ_ONLY)
    async def list_ingestions(project: ProjectId, ctx: Context) -> list[IngestionSummary]:
        """List the ingestions of a project: what each copies, from where to where."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                ingestions = await services.ingestions.list(project)
                missing = await services.ingestions.missing_grants(ingestions)
        return [_ingestion(p, missing[p.id]) for p in ingestions]

    @server.tool(annotations=RUNS_INGESTION)
    async def run_ingestion(project: ProjectId, ingestion: IngestionId, ctx: Context) -> RunSummary:
        """Queue a run of an ingestion, to refresh the tables it writes. Returns at once: the
        orchestrator starts the run when the ingestion is free, so follow it with list_runs."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                run = await services.ingestions.start_run(project, ingestion)
                usable = await services.ingestions.usable_accounts(project)
        return _run(RunRead.of(run, usable))

    @server.tool(annotations=READ_ONLY)
    async def list_runs(
        project: ProjectId,
        ingestion: IngestionId,
        limit: Annotated[int, Field(ge=1, le=100, description="Runs to return")] = 5,
        *,
        ctx: Context,
    ) -> list[RunSummary]:
        """List an ingestion's latest runs, newest first: their status, rows written, errors."""
        with _app_errors():
            async with open_services(caller(ctx)) as services:
                runs = await services.ingestions.list_runs(project, ingestion, limit)
                usable = await services.ingestions.usable_accounts(project)
        return [_run(RunRead.of(r, usable)) for r in runs]

    return server


DEFAULT_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "[::1]", "control-plane")


def _transport_security(allowed_hosts: Sequence[str]) -> TransportSecuritySettings:
    if "*" in allowed_hosts:
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    hosts: list[str] = []
    origins: list[str] = []
    for host in allowed_hosts:
        hosts.extend((host, f"{host}:*"))
        origins.extend(
            (f"http://{host}", f"https://{host}", f"http://{host}:*", f"https://{host}:*")
        )
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=hosts,
        allowed_origins=origins,
    )


def mount_mcp(
    app: FastAPI,
    server: MCPServer,
    authenticator: Authenticator,
    allowed_hosts: Sequence[str] = DEFAULT_ALLOWED_HOSTS,
) -> None:
    """Serves `server` at /mcp. Its session manager must run in the app's lifespan."""
    # json_response and stateless_http: every call is one plain request and response,
    # with no session to keep. Enough for tools that only read.
    http = server.streamable_http_app(
        json_response=True,
        stateless_http=True,
        transport_security=_transport_security(allowed_hosts),
    )
    # Its route is /mcp already. Taken over as a route, not mounted, so /mcp needs no
    # trailing slash and paths outside it keep the API's own 404 response.
    for route in http.routes:
        assert isinstance(route, Route)
        app.router.routes.append(
            Route(route.path, CallerGuard(route.endpoint, authenticator), methods=route.methods)
        )
    if not authenticator.enabled:
        return

    @app.get(RESOURCE_METADATA_PATH, include_in_schema=False)
    async def resource_metadata(request: Request) -> dict[str, object]:
        # Ternakdata is the MCP server's authorization server too.
        return {
            "resource": mcp_url(request),
            "resource_name": "Ternakdata",
            "authorization_servers": [base_url(request)],
            "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"],
        }


class CallerGuard:
    """Finds out who calls the MCP server, and lets only registered users through.

    MCP clients send no cookies, so unlike the API only a bearer token counts: an agent's
    access token, valid only for this server's URL, or a service account's `tdk_` token.
    The answer to a request without a valid one points to the resource metadata, where
    clients find the authorization server. The caller is left on the request, for
    `caller_from_request`.
    """

    def __init__(self, app: ASGIApp, authenticator: Authenticator) -> None:
        self.app = app
        self.authenticator = authenticator

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        request = Request(scope)
        try:
            async with request.app.state.runtime.open_db() as db:
                principal = await self.authenticator.authenticate_mcp(
                    db,
                    authorization=request.headers.get("authorization"),
                    resource=mcp_url(request),
                )
        except UnauthenticatedError as exc:
            await self._unauthorized(request, invalid=exc.invalid_token)(scope, receive, send)
            return
        scope.setdefault("state", {})["principal"] = principal
        await self.app(scope, receive, send)

    @staticmethod
    def _unauthorized(request: Request, *, invalid: bool) -> JSONResponse:
        metadata = base_url(request) + RESOURCE_METADATA_PATH
        # RFC 6750: no error code when no token was sent at all.
        error = 'error="invalid_token", ' if invalid else ""
        return JSONResponse(
            {"detail": "Sign in to Ternakdata: a valid access token is required"},
            status_code=401,
            headers={
                "WWW-Authenticate": (
                    f'Bearer {error}resource_metadata="{metadata}", scope="{SCOPE}"'
                )
            },
        )


@contextmanager
def _app_errors() -> Generator[None]:
    """Shows the agent our own errors, whose messages are safe and meant to be read.

    Any other exception becomes a generic "Error executing tool" for the agent.
    """
    try:
        yield
    except AppError as exc:
        raise ToolError(str(exc)) from exc


def _output(result: QueryResult) -> QueryOutput:
    return QueryOutput(
        columns=[ResultColumn(name=c.name, type=c.type) for c in result.columns],
        rows=[list(row) for row in result.rows],
        truncated=result.truncated,
    )


def _text(value: str | int | float | bool) -> str:
    """A parameter's value as the text a query string would give."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _endpoint(endpoint: EndpointRead) -> EndpointSummary:
    return EndpointSummary.model_validate(endpoint.model_dump())


def _collection(
    project: Project, collection: Collection, endpoints: Iterable[EndpointRead]
) -> CollectionSummary:
    """The collection, with those of the project's endpoints that it holds."""
    id_ = short_id(collection.id)
    return CollectionSummary(
        project=NamedRef.model_validate(project),
        id=id_,
        display_name=collection.display_name,
        description=collection.description,
        endpoints=[_endpoint(e) for e in endpoints if any(c.id == id_ for c in e.collections)],
    )


def _ingestion(ingestion: Ingestion, missing: Iterable[MissingGrantRead]) -> IngestionSummary:
    return IngestionSummary(
        id=short_id(ingestion.id),
        display_name=ingestion.display_name,
        connection=ingestion.connection.display_name if ingestion.connection is not None else None,
        source=source_of(ingestion),
        target=target_of(ingestion),
        missing_grants=[grant.message for grant in missing],
    )


def _run(run: RunRead) -> RunSummary:
    return RunSummary(
        id=str(run.id),
        status=run.status,
        details_visible=run.details_visible,
        tables=run.result.tables if isinstance(run.result, IngestionResultRead) else None,
        error=run.error,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )
