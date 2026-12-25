import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta
from functools import partial

import anyio
import httpx
from fastapi import Depends, FastAPI

from control_plane import health, version
from control_plane.auth import router as auth
from control_plane.auth.authenticator import Authenticator
from control_plane.auth.deps import get_principal
from control_plane.auth.oidc import OidcClient
from control_plane.backups import router as backups
from control_plane.catalog_server import router as catalog_server_tokens
from control_plane.catalogs import router as catalogs
from control_plane.connections import router as connections
from control_plane.connectors import router as connectors
from control_plane.console import mount_console
from control_plane.db import create_engine_and_sessions
from control_plane.deps import services_opener
from control_plane.environments import service as environments
from control_plane.errors import register_error_handlers
from control_plane.grants import router as grants
from control_plane.grants.after_runs import keep_checking_ended_runs
from control_plane.grants.applier import keep_applying_changes
from control_plane.grants.full_check import keep_checking_everything
from control_plane.groups import router as groups
from control_plane.ingestions import router as ingestions
from control_plane.issuer import router as issuer_endpoints
from control_plane.issuer.keys import KeyRing
from control_plane.issuer.service import Issuer, IssuerAuth
from control_plane.issuer.subjects import (
    CATALOG_SERVER_AUDIENCE,
    CONTROL_PLANE,
    ProjectSubject,
)
from control_plane.jobs import router as jobs
from control_plane.lakekeeper.bootstrap import bootstrap
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.mcp_server.server import create_mcp_server, mount_mcp
from control_plane.members import router as members
from control_plane.oauth import api as oauth_api
from control_plane.oauth import router as oauth
from control_plane.oauth.clients import ClientResolver
from control_plane.orchestrators import router as orchestrators
from control_plane.projects import router as projects
from control_plane.queries import router as queries
from control_plane.runs import internal, outputs_router
from control_plane.runs import router as runs
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.outputs import RUN_OUTPUTS_BUCKET, prepare_storage
from control_plane.runs.tokens import issue_query_token
from control_plane.runtime import Runtime
from control_plane.s3.client import (
    S3ObjectStorage,
    S3RunOutputStorage,
    create_s3_client,
    create_sts_client,
)
from control_plane.sealing import SecretBox
from control_plane.service_accounts import router as service_accounts
from control_plane.settings import Settings, get_settings
from control_plane.sharing import router as sharing
from control_plane.sharing.protocols.registry import PROTOCOLS
from control_plane.spark.engine import SparkConnectEngine
from control_plane.token_endpoint import create_token_router
from control_plane.transformations import kinds_router as transformation_kinds
from control_plane.transformations import router as transformations
from control_plane.users import router as users
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.volumes import router as volumes
from control_plane.volumes import signer_router as volume_signer
from control_plane.volumes.signer import VolumeSigner
from control_plane.volumes.storage import S3VolumeStorage
from control_plane.volumes.uploads import UploadLimits, keep_aborting_expired_uploads
from control_plane.workspaces import router as workspaces
from control_plane.workspaces.blobs import keep_deleting_unused_blobs
from control_plane.workspaces.limits import WorkspaceLimits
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
        sts = create_sts_client(
            resolved_settings.s3_endpoint,
            resolved_settings.s3_region,
            resolved_settings.s3_access_key,
            resolved_settings.s3_secret_key.get_secret_value(),
        )
        lakekeeper_url_internal = (
            resolved_settings.lakekeeper_url_internal or resolved_settings.lakekeeper_url
        )
        s3_endpoint_internal = (
            resolved_settings.s3_endpoint_internal or resolved_settings.s3_endpoint
        )
        internal_catalog_uri = lakekeeper_url_internal.rstrip("/") + "/catalog"
        # The volume signer (volumes/signer_router.py), as runs and Spark reach it.
        volume_signer_uri = f"{resolved_settings.issuer_url}/volume-signer"
        run_outputs = S3RunOutputStorage(s3, RUN_OUTPUTS_BUCKET)
        if not resolved_auth.enabled:
            logger.warning("No IdP configured (OIDC_ISSUER): authentication is off")

        storage = S3Storage(
            endpoint=s3_endpoint_internal,
            region=resolved_settings.s3_region,
            access_key=resolved_settings.s3_access_key,
            secret_key=resolved_settings.s3_secret_key.get_secret_value(),
        )
        secret_box = SecretBox(resolved_settings.secrets_encryption_key.get_secret_value())
        # Keys before serving: Lakekeeper fetches them once the control plane is healthy.
        keys = KeyRing(session_factory, secret_box)
        issuer = Issuer(resolved_settings.issuer_url, keys)

        def query_token(subject: ProjectSubject, valid_for: float) -> str:
            return issue_query_token(issuer, subject, timedelta(seconds=valid_for)).value

        async def prepare_catalog_server(catalog_server: LakekeeperClient) -> None:
            await bootstrap(http)
            login_enabled = resolved_auth.enabled
            for keep in (keep_applying_changes, keep_checking_ended_runs, keep_checking_everything):
                background.start_soon(
                    partial(keep, session_factory, catalog_server, login_enabled=login_enabled)
                )

        try:
            await keys.refresh()
            async with (
                httpx.AsyncClient(
                    base_url=resolved_settings.lakekeeper_url,
                    timeout=10,
                    auth=IssuerAuth(issuer, CONTROL_PLANE, CATALOG_SERVER_AUDIENCE),
                ) as http,
                app.state.mcp_server.session_manager.run(),
                ClientResolver() as clients,
                # Streams the files of volumes. A timeout counts the wait for one chunk.
                httpx.AsyncClient(timeout=httpx.Timeout(60, connect=5)) as volume_http,
                anyio.create_task_group() as background,
            ):
                catalog_server = LakekeeperClient(http, storage)
                app.state.runtime = Runtime(
                    open_db=session_factory,
                    authenticator=resolved_auth,
                    secret_box=secret_box,
                    issuer=issuer,
                    catalog_server=catalog_server,
                    object_storage=S3ObjectStorage(s3, sts),
                    volume_storage=S3VolumeStorage(
                        s3,
                        volume_http,
                        resolved_settings.s3_access_key,
                        resolved_settings.s3_secret_key.get_secret_value(),
                    ),
                    volume_signer=VolumeSigner(
                        s3_endpoint_internal,
                        resolved_settings.s3_region,
                        resolved_settings.s3_access_key,
                        resolved_settings.s3_secret_key.get_secret_value(),
                        issuer,
                    ),
                    upload_limits=UploadLimits(
                        max_file_size=resolved_settings.volume_max_file_size,
                        part_size=resolved_settings.volume_part_size,
                        max_uploads=resolved_settings.volume_max_uploads,
                    ),
                    workspace_limits=WorkspaceLimits(
                        max_file_size=resolved_settings.workspace_max_file_size,
                        max_size=resolved_settings.workspace_max_size,
                        max_per_member=resolved_settings.workspace_max_per_member,
                    ),
                    query_engine=SparkConnectEngine(
                        resolved_settings.spark_connect_url,
                        catalog_uri=internal_catalog_uri,
                        volume_signer_uri=volume_signer_uri,
                        timeout=resolved_settings.query_timeout.total_seconds(),
                        query_token=query_token,
                    ),
                    probes=probes(Options(allow_private=resolved_settings.allow_private_sources)),
                    run_environment=RunEnvironment(
                        catalog_uri=internal_catalog_uri,
                        storage_endpoint=s3_endpoint_internal,
                        storage_region=resolved_settings.s3_region,
                        volume_signer_uri=volume_signer_uri,
                        run_output_uri=f"{resolved_settings.issuer_url}/run-outputs/v1/output",
                        storage_key_lifetime=timedelta(
                            seconds=resolved_settings.run_timeout_seconds
                        ),
                        run_token_lifetime=resolved_settings.run_token_lifetime,
                        allow_private_sources=resolved_settings.allow_private_sources,
                    ),
                    run_outputs=run_outputs,
                    clients=clients,
                    version=resolved_settings.ternakdata_version,
                    internal_token=(
                        resolved_settings.internal_token.get_secret_value()
                        if resolved_settings.internal_token is not None
                        else None
                    ),
                )
                background.start_soon(keys.keep_refreshing)
                background.start_soon(prepare_catalog_server, catalog_server)
                background.start_soon(prepare_storage, run_outputs)
                background.start_soon(
                    keep_aborting_expired_uploads, session_factory, app.state.runtime.volume_storage
                )
                # Published versions keep the blobs of their files.
                background.start_soon(
                    keep_deleting_unused_blobs, session_factory, [TargetVersionFile.hash]
                )
                # Orchestrators remove the built environment once its row is gone.
                background.start_soon(
                    environments.keep_deleting_unused,
                    session_factory,
                    [TargetVersion.environment_hash],
                )
                yield
                background.cancel_scope.cancel()
        finally:
            await resolved_auth.aclose()
            await engine.dispose()

    app = FastAPI(title="Ternakdata Control Plane", version="0.1.0", lifespan=lifespan)
    register_error_handlers(app)
    # Health stays open, for container and load balancer checks.
    app.include_router(health.router, prefix="/api/v1")
    # For the orchestrator, which signs in with its own token.
    app.include_router(internal.router)
    # The issuer's discovery and keys, plus the shared token endpoint.
    app.include_router(issuer_endpoints.router)
    app.include_router(create_token_router(include_mcp_grants=resolved_auth.enabled))
    # For runs, which sign in with run tokens.
    app.include_router(volume_signer.router)
    app.include_router(outputs_router.router)
    signed_in = [Depends(get_principal)]
    app.include_router(auth.me_router, prefix="/api/v1")
    app.include_router(projects.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(catalogs.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(grants.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(groups.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(volumes.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(workspaces.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(workspaces.file_types_router, prefix="/api/v1", dependencies=signed_in)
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
    app.include_router(catalog_server_tokens.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(service_accounts.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(oauth_api.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(backups.router, prefix="/api/v1", dependencies=signed_in)
    app.include_router(version.router, prefix="/api/v1", dependencies=signed_in)
    if resolved_auth.enabled:
        app.include_router(auth.router)
        # The MCP server's authorization server: signing in needs the IdP.
        app.include_router(oauth.router)

    app.state.mcp_server = create_mcp_server(services_opener(app))
    mount_mcp(app, app.state.mcp_server, resolved_auth, resolved_settings.allowed_hosts)

    if resolved_settings.console_dir is not None:
        mount_console(app, resolved_settings.console_dir)
    return app
