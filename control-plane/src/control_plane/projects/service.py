from collections.abc import Sequence

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project, require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.errors import ConflictError, InvalidRequestError
from control_plane.grants.applier import AccessApplier
from control_plane.ids import new_id, short_id
from control_plane.members.models import ProjectMember
from control_plane.names import Names, commit_named
from control_plane.ports import CatalogServer, CatalogServerError, RunOutputStorage
from control_plane.projects.models import Project, ProjectStatus
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.targets.models import Target
from control_plane.workspaces.service import shared_workspace

NAMES = Names("project", Project)


class ProjectService:
    """Projects, as the caller (`principal`) may see and change them (see control_plane.access)."""

    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        run_outputs: RunOutputStorage,
        applier: AccessApplier,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.run_outputs = run_outputs
        self.applier = applier
        self.principal = principal

    async def list(self) -> Sequence[Project]:
        """The projects the caller is a member of; every project for platform admins."""
        query = select(Project).order_by(Project.created_at, Project.id)
        if not self.principal.is_platform_admin:
            query = query.join(ProjectMember).where(ProjectMember.user_id == self.principal.user_id)
        return (await self.session.scalars(query)).all()

    async def get(self, project_id: str) -> Project:
        return await find_project(self.session, self.principal, project_id)

    async def create(self, data: ProjectCreate) -> Project:
        require_platform_admin(self.principal, "create projects")
        await NAMES.check_free(self.session, data.display_name)
        project = Project(id=await new_id(self.session, Project), display_name=data.display_name)
        self.session.add_all([await shared_workspace(self.session, project.id), project])
        # Saved as "provisioning" first, so a crash during provisioning leaves a
        # visible row that can be retried, not an invisible half-made project.
        await commit_named(self.session)
        await self._provision(project)
        return project

    async def retry(self, project_id: str) -> Project:
        # Finishing a create, so as for create.
        require_platform_admin(self.principal, "retry creating a project")
        project = await self.get(project_id)
        # "provisioning" is allowed too: a row stuck there means the process stopped
        # mid-way. Running provisioning twice is safe because the catalog server call is idempotent.
        if project.status == ProjectStatus.ACTIVE:
            raise ConflictError(f"Project '{project.display_name}' is already active")
        project.status = ProjectStatus.PROVISIONING
        project.status_message = None
        await self.session.commit()
        await self._provision(project)
        return project

    async def rename(self, project_id: str, data: ProjectUpdate) -> Project:
        # Only our display name changes. The catalog server project is named after the id,
        # which never changes, so nothing needs to be synced.
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await NAMES.check_free(self.session, data.display_name, besides=project.id)
        project.display_name = data.display_name
        await commit_named(self.session)
        return project

    async def delete(self, project_id: str, confirm_name: str) -> None:
        require_platform_admin(self.principal, "delete projects")
        project = await self.get(project_id)
        if confirm_name != project.display_name:
            raise InvalidRequestError("confirm_name must match the project's display name")
        # Catalogs hold data, so they are deleted one by one, never as a side effect.
        if await self.session.scalar(select(exists().where(Catalog.project_id == project.id))):
            raise ConflictError(
                f"Project '{project.display_name}' still has catalogs. Delete them first."
            )
        await self.applier.lock()
        # Catalog server first: if it fails, the row stays and the delete can be repeated.
        # CatalogServerError propagates and becomes a 502 response.
        await self.catalog_server.delete_project(project.id)
        # Only jobs with a script are left: they need no catalog. Their service accounts stay
        # while they run as them, so they go before the project.
        targets = select(Target.id).where(Target.project_id == project.id)
        for target_id in (await self.session.scalars(targets)).all():
            await self.run_outputs.delete_target(target_id)
        await self.session.execute(delete(Target).where(Target.project_id == project.id))
        await self.session.delete(project)
        await self.session.commit()

    async def _provision(self, project: Project) -> None:
        await self.applier.lock()
        try:
            server_project_id = await self.catalog_server.create_project(
                project.id, short_id(project.id)
            )
            await self.applier.apply_members(project.id)
        except CatalogServerError as exc:
            project.status = ProjectStatus.FAILED
            project.status_message = str(exc)
        else:
            project.catalog_server_project_id = server_project_id
            project.status = ProjectStatus.ACTIVE
        await self.session.commit()
