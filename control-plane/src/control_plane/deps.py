"""Wiring: thin FastAPI adapters exposing `app.state.runtime` and its services.

Tests populate `app.state.runtime` with fakes or replace fields on it via
`dataclasses.replace`.
"""

from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.deps import PrincipalDep
from control_plane.auth.principal import Principal
from control_plane.backups.service import BackupService
from control_plane.catalogs.service import CatalogService
from control_plane.connections.service import ConnectionService
from control_plane.db import SessionDep
from control_plane.grants.applier import AccessApplier
from control_plane.grants.service import GrantService
from control_plane.groups.service import GroupService
from control_plane.ingestions.service import IngestionService
from control_plane.issuer.service import Issuer
from control_plane.jobs.service import JobService
from control_plane.mcp_server.server import OpenServices
from control_plane.members.service import MemberService
from control_plane.oauth.clients import ClientResolver
from control_plane.oauth.service import OAuthService
from control_plane.ports import CatalogServer
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.service import RunService
from control_plane.runtime import Runtime
from control_plane.service_accounts.service import ServiceAccountService
from control_plane.sharing.service import SharingService
from control_plane.transformations.service import TransformationService
from control_plane.users.service import UserService
from control_plane.volumes.service import VolumeService
from control_plane.workspaces.service import WorkspaceService


def get_runtime(request: Request) -> Runtime:
    return request.app.state.runtime


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


def _from_runtime[T](getter: Callable[[Runtime], T]) -> Any:
    def dependency(runtime: RuntimeDep) -> T:
        return getter(runtime)

    return Depends(dependency)


def _service[T](builder: Callable[[Runtime, AsyncSession, Principal], T]) -> Any:
    def dependency(runtime: RuntimeDep, session: SessionDep, principal: PrincipalDep) -> T:
        return builder(runtime, session, principal)

    return Depends(dependency)


CatalogServerDep = Annotated[CatalogServer, _from_runtime(lambda runtime: runtime.catalog_server)]
IssuerDep = Annotated[Issuer, _from_runtime(lambda runtime: runtime.issuer)]
RunEnvironmentDep = Annotated[
    RunEnvironment, _from_runtime(lambda runtime: runtime.run_environment)
]
ClientResolverDep = Annotated[ClientResolver, _from_runtime(lambda runtime: runtime.clients)]

OAuthServiceDep = Annotated[OAuthService, _service(Runtime.oauth)]
ProjectServiceDep = Annotated[ProjectService, _service(Runtime.projects)]
CatalogServiceDep = Annotated[CatalogService, _service(Runtime.catalogs)]
GrantServiceDep = Annotated[GrantService, _service(Runtime.grants)]
GroupServiceDep = Annotated[GroupService, _service(Runtime.groups)]
VolumeServiceDep = Annotated[VolumeService, _service(Runtime.volumes)]
WorkspaceServiceDep = Annotated[WorkspaceService, _service(Runtime.workspaces)]
QueryServiceDep = Annotated[QueryService, _service(Runtime.queries)]
ConnectionServiceDep = Annotated[ConnectionService, _service(Runtime.connections)]
IngestionServiceDep = Annotated[IngestionService, _service(Runtime.ingestions)]
TransformationServiceDep = Annotated[TransformationService, _service(Runtime.transformations)]
JobServiceDep = Annotated[JobService, _service(Runtime.jobs)]
RunServiceDep = Annotated[RunService, _service(Runtime.runs)]
MemberServiceDep = Annotated[MemberService, _service(Runtime.members)]
UserServiceDep = Annotated[UserService, _service(Runtime.users)]
ServiceAccountServiceDep = Annotated[ServiceAccountService, _service(Runtime.service_accounts)]
SharingServiceDep = Annotated[SharingService, _service(Runtime.sharing)]
BackupServiceDep = Annotated[BackupService, _service(Runtime.backups)]


# What a route that changes people, groups or grants may answer besides (`say_if_waiting`).
MAY_WAIT: dict[int | str, dict[str, Any]] = {
    status.HTTP_202_ACCEPTED: {
        "description": "Saved, but the catalog server does not have the change of access yet. It "
        "is tried again until it does"
    }
}


def say_if_waiting(response: Response, applier: AccessApplier) -> None:
    """Answers 202 when the change was saved, but not applied to the catalog server yet."""
    if applier.waiting:
        response.status_code = status.HTTP_202_ACCEPTED


def services_opener(app: FastAPI) -> OpenServices:
    """Opens the services outside an HTTP request, for MCP tools, acting as the tool's caller."""
    return lambda principal: app.state.runtime.open_mcp_services(principal)
