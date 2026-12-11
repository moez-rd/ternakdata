"""Wiring: hands shared resources and port implementations from `app.state.runtime` to
HTTP endpoints and MCP tools.

Tests populate `app.state.runtime` with fakes or override individual dependencies via
`app.dependency_overrides`.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Request

from control_plane.auth.deps import PrincipalDep
from control_plane.auth.principal import Principal
from control_plane.catalogs.service import CatalogService
from control_plane.connections.service import ConnectionService
from control_plane.db import SessionDep
from control_plane.ingestions.service import IngestionService
from control_plane.jobs.service import JobService
from control_plane.mcp_server.server import OpenServices, Services
from control_plane.members.service import MemberService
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
from control_plane.runs.service import RunService
from control_plane.runtime import Runtime
from control_plane.sealing import SecretBox
from control_plane.service_accounts.service import ServiceAccountService
from control_plane.settings import get_settings
from control_plane.sharing.service import EndpointService
from control_plane.transformations.service import TransformationService
from control_plane.users.service import UserService


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


def get_lakekeeper_http(runtime: RuntimeDep) -> httpx.AsyncClient | None:
    return runtime.lakekeeper_http


LakekeeperHttpDep = Annotated[httpx.AsyncClient | None, Depends(get_lakekeeper_http)]


def get_catalog_server(runtime: RuntimeDep) -> CatalogServer:
    return runtime.catalog_server


CatalogServerDep = Annotated[CatalogServer, Depends(get_catalog_server)]


def get_object_storage(runtime: RuntimeDep) -> ObjectStorage:
    return runtime.object_storage


ObjectStorageDep = Annotated[ObjectStorage, Depends(get_object_storage)]


def get_query_engine(runtime: RuntimeDep) -> QueryEngine:
    return runtime.query_engine


QueryEngineDep = Annotated[QueryEngine, Depends(get_query_engine)]


def get_source_database(runtime: RuntimeDep) -> SourceDatabase:
    return runtime.source_database


SourceDatabaseDep = Annotated[SourceDatabase, Depends(get_source_database)]


def get_source_api(runtime: RuntimeDep) -> SourceApi:
    return runtime.source_api


SourceApiDep = Annotated[SourceApi, Depends(get_source_api)]


def get_secret_box(runtime: RuntimeDep) -> SecretBox:
    return runtime.secret_box


SecretBoxDep = Annotated[SecretBox, Depends(get_secret_box)]


def get_run_environment(runtime: RuntimeDep) -> RunEnvironment:
    return runtime.run_environment


RunEnvironmentDep = Annotated[RunEnvironment, Depends(get_run_environment)]


def get_issuer(runtime: RuntimeDep) -> str | None:
    """The IdP's issuer, which users registered by subject belong to. None without an IdP."""
    return runtime.issuer


IssuerDep = Annotated[str | None, Depends(get_issuer)]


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


def get_query_service(
    session: SessionDep, engine: QueryEngineDep, principal: PrincipalDep
) -> QueryService:
    return QueryService(session, engine, principal)


QueryServiceDep = Annotated[QueryService, Depends(get_query_service)]


def get_connection_service(
    session: SessionDep,
    sources: SourceDatabaseDep,
    apis: SourceApiDep,
    secret_box: SecretBoxDep,
    principal: PrincipalDep,
) -> ConnectionService:
    return ConnectionService(session, sources, apis, secret_box, principal)


ConnectionServiceDep = Annotated[ConnectionService, Depends(get_connection_service)]


def get_ingestion_service(session: SessionDep, principal: PrincipalDep) -> IngestionService:
    return IngestionService(session, principal)


IngestionServiceDep = Annotated[IngestionService, Depends(get_ingestion_service)]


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


def get_run_service(session: SessionDep, principal: PrincipalDep) -> RunService:
    return RunService(session, principal)


RunServiceDep = Annotated[RunService, Depends(get_run_service)]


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
    """Opens the services outside an HTTP request, for MCP tools, acting as the tool's caller."""

    @asynccontextmanager
    async def open_services(principal: Principal) -> AsyncGenerator[Services]:
        runtime: Runtime = app.state.runtime
        async with runtime.open_db() as session:
            yield Services(
                projects=ProjectService(session, runtime.catalog_server, principal),
                catalogs=CatalogService(
                    session, runtime.catalog_server, runtime.object_storage, principal
                ),
                queries=QueryService(session, runtime.query_engine, principal),
                ingestions=IngestionService(session, principal),
                endpoints=EndpointService(session, runtime.query_engine, principal, runtime.issuer),
            )

    return open_services
