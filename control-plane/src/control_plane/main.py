import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI

from control_plane import health
from control_plane.auth import router as auth
from control_plane.auth.authenticator import Authenticator, ServiceTokenAuth
from control_plane.auth.deps import get_principal
from control_plane.auth.oidc import OidcClient
from control_plane.catalogs import router as catalogs
from control_plane.connections import router as connections
from control_plane.console import mount_console
from control_plane.db import SessionLocal, engine
from control_plane.deps import services_opener
from control_plane.endpoints import router as endpoints
from control_plane.errors import register_error_handlers
from control_plane.jobs import router as jobs
from control_plane.mcp_server.server import create_mcp_server, mount_mcp
from control_plane.members import router as members
from control_plane.orchestrators import router as orchestrators
from control_plane.pipelines import router as pipelines
from control_plane.projects import router as projects
from control_plane.queries import router as queries
from control_plane.runs import internal
from control_plane.runs.environment import RunEnvironment
from control_plane.s3.client import create_s3_client
from control_plane.service_accounts import router as service_accounts
from control_plane.settings import Settings, get_settings
from control_plane.spark.engine import SparkConnectEngine
from control_plane.transformations import router as transformations
from control_plane.users import router as users

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()
    app.state.s3 = create_s3_client(
        settings.s3_endpoint,
        settings.s3_region,
        settings.s3_access_key,
        settings.s3_secret_key.get_secret_value(),
    )

    authenticator: Authenticator = app.state.authenticator
    # With an IdP, Lakekeeper is called with the control plane's own token.
    lakekeeper_auth = (
        ServiceTokenAuth(authenticator.oidc, settings.lakekeeper_token_scope)
        if authenticator.oidc is not None
        else None
    )
    # Lakekeeper as Spark reaches it, inside compose.
    spark_catalog_uri = settings.lakekeeper_url_internal.rstrip("/") + "/catalog"
    if not authenticator.enabled:
        logger.warning("No IdP configured (OIDC_ISSUER): authentication is off")

    try:
        async with (
            httpx.AsyncClient(
                base_url=settings.lakekeeper_url, timeout=10, auth=lakekeeper_auth
            ) as http,
            app.state.mcp_server.session_manager.run(),
        ):
            app.state.lakekeeper_http = http
            app.state.query_engine = SparkConnectEngine(
                settings.spark_connect_url,
                catalog_uri=spark_catalog_uri,
                timeout=settings.query_timeout.total_seconds(),
                catalog_token=lakekeeper_auth.token if lakekeeper_auth is not None else None,
            )
            app.state.run_environment = RunEnvironment(
                catalog_uri=settings.lakekeeper_url.rstrip("/") + "/catalog",
                storage_endpoint=settings.s3_endpoint,
                storage_region=settings.s3_region,
                storage_access_key=settings.s3_access_key,
                storage_secret_key=settings.s3_secret_key.get_secret_value(),
                spark_remote=settings.spark_connect_url,
                spark_catalog_uri=spark_catalog_uri,
                oidc=authenticator.oidc,
                token_scope=settings.lakekeeper_token_scope,
                spark_token_url=settings.oidc_token_url_internal,
                allow_private_sources=settings.allow_private_sources,
            )
            yield
    finally:
        await authenticator.aclose()
        await engine.dispose()


def create_authenticator(settings: Settings) -> Authenticator:
    config = settings.oidc_config()
    oidc = OidcClient(config, httpx.AsyncClient(timeout=10)) if config is not None else None
    return Authenticator(oidc, settings.session_lifetime, frozenset(settings.platform_admins))


def create_app(authenticator: Authenticator | None = None) -> FastAPI:
    """The control plane. Tests pass their own authenticator (a fake IdP, or none)."""
    app = FastAPI(title="Ternakdata Control Plane", version="0.1.0", lifespan=lifespan)
    app.state.authenticator = authenticator or create_authenticator(get_settings())
    # Database sessions for code outside FastAPI's dependencies (the MCP server).
    # Tests replace it, as they override get_session.
    app.state.open_db = SessionLocal
    register_error_handlers(app)
    # Health stays open, for container and load balancer checks.
    app.include_router(health.router, prefix="/api/v1")
    # For the orchestrator, which signs in with its own token.
    app.include_router(internal.router)
    signed_in = [Depends(get_principal)]
    app.include_router(auth.me_router, prefix="/api/v1")
    app.include_router(projects.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(catalogs.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(queries.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(connections.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(pipelines.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(transformations.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(jobs.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(endpoints.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(endpoints.shared_router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(orchestrators.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(members.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(users.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(service_accounts.router, prefix="/api/v1", dependencies=signed_in)
    if app.state.authenticator.enabled:
        app.include_router(auth.router)

    app.state.mcp_server = create_mcp_server(services_opener(app))
    mount_mcp(app, app.state.mcp_server, app.state.authenticator)

    console_dir = get_settings().console_dir
    if console_dir is not None:
        mount_console(app, console_dir)
    return app


app = create_app()
