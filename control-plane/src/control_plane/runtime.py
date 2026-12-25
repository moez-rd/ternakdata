"""Long-lived resources and output port adapters owned by an application's lifespan."""

from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import Principal
from control_plane.backups.service import BackupService
from control_plane.catalogs.service import CatalogService
from control_plane.connections.service import ConnectionService
from control_plane.db import OpenDb
from control_plane.grants.applier import AccessApplier
from control_plane.grants.service import GrantService
from control_plane.groups.service import GroupService
from control_plane.ingestions.service import IngestionService
from control_plane.issuer.service import Issuer
from control_plane.jobs.service import JobService
from control_plane.mcp_server.server import Services
from control_plane.members.service import MemberService
from control_plane.oauth.clients import ClientResolver
from control_plane.oauth.service import OAuthService
from control_plane.ports import (
    CatalogServer,
    ObjectStorage,
    QueryEngine,
    RunOutputStorage,
    VolumeStorage,
)
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.service import RunService
from control_plane.sealing import SecretBox
from control_plane.service_accounts.service import ServiceAccountService
from control_plane.sharing.service import SharingService
from control_plane.transformations.service import TransformationService
from control_plane.users.service import UserService
from control_plane.volumes.service import VolumeService
from control_plane.volumes.signer import VolumeSigner
from control_plane.volumes.uploads import UploadLimits
from control_plane.workspaces.limits import WorkspaceLimits
from control_plane.workspaces.service import WorkspaceService
from ternakdata_connectors.base import Probe


@dataclass(frozen=True)
class Runtime:
    """Shared adapters and session factory used by both HTTP dependencies and MCP tools.

    Built once in `main.lifespan` for production, or populated with in-memory fakes on
    `app.state.runtime` in tests.
    """

    open_db: OpenDb
    authenticator: Authenticator
    secret_box: SecretBox
    # Ternakdata's own issuer, of machine identities.
    issuer: Issuer
    catalog_server: CatalogServer
    object_storage: ObjectStorage
    # The files of volumes, and the limits of uploads to them.
    volume_storage: VolumeStorage
    upload_limits: UploadLimits
    # Signs runs' S3 requests for the files of volumes.
    volume_signer: VolumeSigner
    workspace_limits: WorkspaceLimits
    query_engine: QueryEngine
    # One per connector, by kind.
    probes: Mapping[str, Probe[Any]]
    run_environment: RunEnvironment
    # What runs keep as their output: executed notebooks.
    run_outputs: RunOutputStorage
    # MCP clients that sign people in, for the authorization server.
    clients: ClientResolver
    # The Ternakdata version of the image this runs from.
    version: str
    # Secret shared with the orchestrator for internal endpoints.
    internal_token: str | None = field(default=None, repr=False)

    def oauth(self, session: AsyncSession, principal: Principal) -> OAuthService:
        return OAuthService(session, principal)

    def applier(self, session: AsyncSession) -> AccessApplier:
        """Applies the changes of people and grants made in `session` to the catalog server."""
        return AccessApplier(session, self.catalog_server, login_enabled=self.authenticator.enabled)

    def projects(self, session: AsyncSession, principal: Principal) -> ProjectService:
        return ProjectService(
            session, self.catalog_server, self.run_outputs, self.applier(session), principal
        )

    def catalogs(self, session: AsyncSession, principal: Principal) -> CatalogService:
        return CatalogService(
            session,
            self.catalog_server,
            self.object_storage,
            self.applier(session),
            principal,
        )

    def grants(self, session: AsyncSession, principal: Principal) -> GrantService:
        return GrantService(session, self.catalog_server, self.applier(session), principal)

    def groups(self, session: AsyncSession, principal: Principal) -> GroupService:
        return GroupService(session, self.applier(session), principal)

    def volumes(self, session: AsyncSession, principal: Principal) -> VolumeService:
        return VolumeService(
            session,
            self.catalog_server,
            self.applier(session),
            self.volume_storage,
            self.upload_limits,
            principal,
        )

    def workspaces(self, session: AsyncSession, principal: Principal) -> WorkspaceService:
        return WorkspaceService(session, self.workspace_limits, principal)

    def queries(self, session: AsyncSession, principal: Principal) -> QueryService:
        return QueryService(session, self.query_engine, principal)

    def connections(self, session: AsyncSession, principal: Principal) -> ConnectionService:
        return ConnectionService(session, self.probes, self.secret_box, principal)

    def ingestions(self, session: AsyncSession, principal: Principal) -> IngestionService:
        return IngestionService(session, principal)

    def transformations(self, session: AsyncSession, principal: Principal) -> TransformationService:
        return TransformationService(session, self.secret_box, principal)

    def jobs(self, session: AsyncSession, principal: Principal) -> JobService:
        return JobService(session, self.secret_box, self.run_outputs, principal)

    def runs(self, session: AsyncSession, principal: Principal) -> RunService:
        return RunService(session, self.run_outputs, principal)

    def members(self, session: AsyncSession, principal: Principal) -> MemberService:
        return MemberService(session, self.applier(session), principal)

    def users(self, session: AsyncSession, principal: Principal) -> UserService:
        return UserService(session, self.applier(session), principal)

    def service_accounts(
        self, session: AsyncSession, principal: Principal
    ) -> ServiceAccountService:
        return ServiceAccountService(session, self.applier(session), principal)

    def sharing(self, session: AsyncSession, principal: Principal) -> SharingService:
        return SharingService(session, self.query_engine, principal)

    def backups(self, session: AsyncSession, principal: Principal) -> BackupService:
        return BackupService(session, principal)

    def mcp_services(self, session: AsyncSession, principal: Principal) -> Services:
        return Services(
            projects=self.projects(session, principal),
            catalogs=self.catalogs(session, principal),
            queries=self.queries(session, principal),
            ingestions=self.ingestions(session, principal),
            sharing=self.sharing(session, principal),
        )

    @asynccontextmanager
    async def open_mcp_services(self, principal: Principal) -> AsyncGenerator[Services]:
        async with self.open_db() as session:
            yield self.mcp_services(session, principal)
