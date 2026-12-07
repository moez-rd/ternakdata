"""Wiring: hands shared resources and port implementations to endpoints and MCP tools.

Tests replace any of these with `app.dependency_overrides`.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Request

from control_plane.auth.deps import AuthenticatorDep, PrincipalDep
from control_plane.auth.principal import Principal
from control_plane.catalogs.service import CatalogService
from control_plane.connections.service import ConnectionService
from control_plane.db import SessionDep
from control_plane.endpoints.service import EndpointService
from control_plane.jobs.service import JobService
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.mcp_server.server import OpenServices, Services
from control_plane.members.service import MemberService
from control_plane.pipelines.service import PipelineService
from control_plane.ports import (
    CatalogServer,
    ObjectStorage,
    QueryEngine,
    SourceApi,
    SourceDatabase,
)
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.environment import RunEnvironment
from control_plane.s3.client import S3ObjectStorage
from control_plane.sealing import SecretBox
from control_plane.service_accounts.service import ServiceAccountService
from control_plane.settings import get_settings
from control_plane.sources.postgres import PostgresSources
from control_plane.sources.rest_api import RestApiSources
from control_plane.transformations.service import TransformationService
from control_plane.users.service import UserService


def get_lakekeeper_http(request: Request) -> httpx.AsyncClient:
    return request.app.state.lakekeeper_http


LakekeeperHttpDep = Annotated[httpx.AsyncClient, Depends(get_lakekeeper_http)]


def get_catalog_server(http: LakekeeperHttpDep) -> CatalogServer:
    # The only place that knows the catalog server is Lakekeeper.
    settings = get_settings()
    storage = S3Storage(
        endpoint=settings.s3_endpoint_internal,
        region=settings.s3_region,
        access_key=settings.s3_access_key,
        secret_key=settings.s3_secret_key.get_secret_value(),
    )
    return LakekeeperClient(http, storage)


CatalogServerDep = Annotated[CatalogServer, Depends(get_catalog_server)]


def get_object_storage(request: Request) -> ObjectStorage:
    # The only place that knows the object storage is S3 (RustFS).
    return S3ObjectStorage(request.app.state.s3)


ObjectStorageDep = Annotated[ObjectStorage, Depends(get_object_storage)]


def get_project_service(
    session: SessionDep, catalog_server: CatalogServerDep, principal: PrincipalDep
) -> ProjectService:
    return ProjectService(session, catalog_server, principal)


ProjectServiceDep = Annotated[ProjectService, Depends(get_project_service)]


def get_catalog_service(
    session: SessionDep,
    catalog_server: CatalogServerDep,
    object_storage: ObjectStorageDep,
    principal: PrincipalDep,
) -> CatalogService:
    return CatalogService(session, catalog_server, object_storage, principal)


CatalogServiceDep = Annotated[CatalogService, Depends(get_catalog_service)]


def get_query_engine(request: Request) -> QueryEngine:
    # The only place that knows the query engine is Spark (set up in main.lifespan).
    return request.app.state.query_engine


QueryEngineDep = Annotated[QueryEngine, Depends(get_query_engine)]


def get_query_service(
    session: SessionDep, engine: QueryEngineDep, principal: PrincipalDep
) -> QueryService:
    return QueryService(session, engine, principal)


QueryServiceDep = Annotated[QueryService, Depends(get_query_service)]


def get_source_database() -> SourceDatabase:
    # The only place that knows connections lead to PostgreSQL databases.
    return PostgresSources()


SourceDatabaseDep = Annotated[SourceDatabase, Depends(get_source_database)]


def get_source_api() -> SourceApi:
    return RestApiSources(allow_private=get_settings().allow_private_sources)


SourceApiDep = Annotated[SourceApi, Depends(get_source_api)]


def get_secret_box() -> SecretBox:
    return SecretBox(get_settings().secrets_encryption_key.get_secret_value())


SecretBoxDep = Annotated[SecretBox, Depends(get_secret_box)]


def get_connection_service(
    session: SessionDep,
    sources: SourceDatabaseDep,
    apis: SourceApiDep,
    secret_box: SecretBoxDep,
    principal: PrincipalDep,
) -> ConnectionService:
    return ConnectionService(session, sources, apis, secret_box, principal)


ConnectionServiceDep = Annotated[ConnectionService, Depends(get_connection_service)]


def get_run_environment(request: Request) -> RunEnvironment:
    # Set up in main.lifespan.
    return request.app.state.run_environment


RunEnvironmentDep = Annotated[RunEnvironment, Depends(get_run_environment)]


def get_pipeline_service(session: SessionDep, principal: PrincipalDep) -> PipelineService:
    return PipelineService(session, principal)


PipelineServiceDep = Annotated[PipelineService, Depends(get_pipeline_service)]


def get_transformation_service(
    session: SessionDep, secret_box: SecretBoxDep, principal: PrincipalDep
) -> TransformationService:
    return TransformationService(
        session,
        secret_box,
        principal,
        allow_local_repositories=get_settings().allow_local_repositories,
    )


TransformationServiceDep = Annotated[TransformationService, Depends(get_transformation_service)]


def get_job_service(session: SessionDep, principal: PrincipalDep) -> JobService:
    return JobService(session, principal)


JobServiceDep = Annotated[JobService, Depends(get_job_service)]


def get_issuer(authenticator: AuthenticatorDep) -> str | None:
    """The IdP's issuer, which users registered by subject belong to. None without an IdP."""
    return authenticator.oidc.config.issuer if authenticator.oidc is not None else None


IssuerDep = Annotated[str | None, Depends(get_issuer)]


def get_member_service(
    session: SessionDep, principal: PrincipalDep, issuer: IssuerDep
) -> MemberService:
    return MemberService(session, principal, issuer)


MemberServiceDep = Annotated[MemberService, Depends(get_member_service)]


def get_user_service(
    session: SessionDep, principal: PrincipalDep, issuer: IssuerDep
) -> UserService:
    return UserService(session, principal, issuer)


UserServiceDep = Annotated[UserService, Depends(get_user_service)]


def get_service_account_service(
    session: SessionDep, principal: PrincipalDep, issuer: IssuerDep
) -> ServiceAccountService:
    return ServiceAccountService(session, principal, issuer)


ServiceAccountServiceDep = Annotated[ServiceAccountService, Depends(get_service_account_service)]


def get_endpoint_service(
    session: SessionDep, engine: QueryEngineDep, principal: PrincipalDep, issuer: IssuerDep
) -> EndpointService:
    return EndpointService(session, engine, principal, issuer)


EndpointServiceDep = Annotated[EndpointService, Depends(get_endpoint_service)]


def services_opener(app: FastAPI) -> OpenServices:
    """Opens the services outside a request, for MCP tools, acting as the tool's caller."""

    @asynccontextmanager
    async def open_services(principal: Principal) -> AsyncGenerator[Services]:
        async with app.state.open_db() as session:
            catalog_server = get_catalog_server(app.state.lakekeeper_http)
            object_storage = S3ObjectStorage(app.state.s3)
            engine = app.state.query_engine
            yield Services(
                projects=ProjectService(session, catalog_server, principal),
                catalogs=CatalogService(session, catalog_server, object_storage, principal),
                queries=QueryService(session, engine, principal),
                pipelines=PipelineService(session, principal),
                endpoints=EndpointService(
                    session, engine, principal, get_issuer(app.state.authenticator)
                ),
            )

    return open_services
