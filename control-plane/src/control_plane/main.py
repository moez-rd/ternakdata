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
from control_plane.connectors import router as connectors
from control_plane.console import mount_console
from control_plane.db import create_engine_and_sessions
from control_plane.deps import services_opener
from control_plane.errors import register_error_handlers
from control_plane.ingestions import router as ingestions
from control_plane.jobs import router as jobs
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.mcp_server.server import create_mcp_server, mount_mcp
from control_plane.members import router as members
from control_plane.orchestrators import router as orchestrators
from control_plane.projects import router as projects
from control_plane.queries import router as queries
from control_plane.runs import internal
from control_plane.runs import router as runs
from control_plane.runs.environment import RunEnvironment
from control_plane.runtime import Runtime
from control_plane.s3.client import S3ObjectStorage, create_s3_client
from control_plane.sealing import SecretBox
from control_plane.service_accounts import router as service_accounts
from control_plane.settings import Settings, get_settings
from control_plane.sharing import router as sharing
from control_plane.sharing.protocols.registry import PROTOCOLS
from control_plane.spark.engine import SparkConnectEngine
from control_plane.transformations import kinds_router as transformation_kinds
from control_plane.transformations import router as transformations
from control_plane.users import router as users
from ternakdata_connectors.base import Options
from ternakdata_connectors.registry import probes

logger = logging.getLogger(__name__)


def create_authenticator(settings: Settings) -> Authenticator:
    config = settings.oidc_config()
    oidc = OidcClient(config, httpx.AsyncClient(timeout=10)) if config is not None else None
    return Authenticator(oidc, settings.session_lifetime, frozenset(settings.platform_admins))


def create_app(
    authenticator: Authenticator | None = None,
    settings: Settings | None = None,
) -> FastAPI:
    """Builds the control plane ASGI application.

    Run in production/development with `uvicorn --factory control_plane.main:create_app`.
    Tests pass their own `authenticator` and populate `app.state.runtime` with fakes.
    """
    resolved_settings = settings or get_settings()
    resolved_auth = authenticator or create_authenticator(resolved_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        engine, session_factory = create_engine_and_sessions(resolved_settings.database_url)
        s3 = create_s3_client(
            resolved_settings.s3_endpoint,
            resolved_settings.s3_region,
            resolved_settings.s3_access_key,
            resolved_settings.s3_secret_key.get_secret_value(),
        )
        lakekeeper_auth = (
            ServiceTokenAuth(resolved_auth.oidc, resolved_settings.lakekeeper_token_scope)
            if resolved_auth.oidc is not None
            else None
        )
        lakekeeper_url_internal = (
            resolved_settings.lakekeeper_url_internal or resolved_settings.lakekeeper_url
        )
        s3_endpoint_internal = (
            resolved_settings.s3_endpoint_internal or resolved_settings.s3_endpoint
        )
        spark_connect_url_internal = (
            resolved_settings.spark_connect_url_internal or resolved_settings.spark_connect_url
        )
        internal_catalog_uri = lakekeeper_url_internal.rstrip("/") + "/catalog"
        if not resolved_auth.enabled:
            logger.warning("No IdP configured (OIDC_ISSUER): authentication is off")

        storage = S3Storage(
            endpoint=s3_endpoint_internal,
            region=resolved_settings.s3_region,
            access_key=resolved_settings.s3_access_key,
            secret_key=resolved_settings.s3_secret_key.get_secret_value(),
        )
        secret_box = SecretBox(resolved_settings.secrets_encryption_key.get_secret_value())

        try:
            async with (
                httpx.AsyncClient(
                    base_url=resolved_settings.lakekeeper_url, timeout=10, auth=lakekeeper_auth
                ) as http,
                app.state.mcp_server.session_manager.run(),
            ):
                app.state.runtime = Runtime(
                    open_db=session_factory,
                    authenticator=resolved_auth,
                    secret_box=secret_box,
                    catalog_server=LakekeeperClient(http, storage),
                    object_storage=S3ObjectStorage(s3),
                    query_engine=SparkConnectEngine(
                        resolved_settings.spark_connect_url,
                        catalog_uri=internal_catalog_uri,
                        timeout=resolved_settings.query_timeout.total_seconds(),
                        catalog_token=(
                            lakekeeper_auth.token if lakekeeper_auth is not None else None
                        ),
                    ),
                    probes=probes(Options(allow_private=resolved_settings.allow_private_sources)),
                    run_environment=RunEnvironment(
                        catalog_uri=internal_catalog_uri,
                        storage_endpoint=s3_endpoint_internal,
                        storage_region=resolved_settings.s3_region,
                        storage_access_key=resolved_settings.s3_access_key,
                        storage_secret_key=resolved_settings.s3_secret_key.get_secret_value(),
                        spark_remote=spark_connect_url_internal,
                        oidc=resolved_auth.oidc,
                        token_scope=resolved_settings.lakekeeper_token_scope,
                        allow_private_sources=resolved_settings.allow_private_sources,
                    ),
                    lakekeeper_http=http,
                )
                yield
        finally:
            await resolved_auth.aclose()
            await engine.dispose()

    app = FastAPI(title="Ternakdata Control Plane", version="0.1.0", lifespan=lifespan)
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
    app.include_router(connectors.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(connections.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(ingestions.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(transformations.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(transformation_kinds.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(jobs.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(runs.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(sharing.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(sharing.shared_router, prefix="/api/v1", dependencies=signed_in)
    for protocol in PROTOCOLS.values():
        if protocol.router is not None:
            app.include_router(protocol.router(), prefix="/api/v1", dependencies=signed_in)
    app.include_router(orchestrators.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(members.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(users.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(service_accounts.router, prefix="/api/v1", dependencies=signed_in)
    if resolved_auth.enabled:
        app.include_router(auth.router)

    app.state.mcp_server = create_mcp_server(services_opener(app))
    mount_mcp(app, app.state.mcp_server, resolved_auth, resolved_settings.allowed_hosts)

    if resolved_settings.console_dir is not None:
        mount_console(app, resolved_settings.console_dir)
    return app
