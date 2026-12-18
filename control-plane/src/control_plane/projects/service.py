import uuid
from collections.abc import Sequence

from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project, require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.errors import ConflictError, InvalidRequestError
from control_plane.members.models import ProjectMember
from control_plane.ports import CatalogServer, CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.workspaces.service import shared_workspace


class ProjectService:
    """Projects, as the caller (`principal`) may see and change them (see control_plane.access)."""

    def __init__(
        self, session: AsyncSession, catalog_server: CatalogServer, principal: Principal
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.principal = principal

    async def list(self) -> Sequence[Project]:
        """The projects the caller is a member of; every project for platform admins."""
        query = select(Project).order_by(Project.created_at, Project.id)
        if not self.principal.is_platform_admin:
            query = query.join(ProjectMember).where(ProjectMember.user_id == self.principal.user_id)
        return (await self.session.scalars(query)).all()

    async def get(self, slug: str) -> Project:
        return await find_project(self.session, self.principal, slug)

    async def create(self, data: ProjectCreate) -> Project:
        require_platform_admin(self.principal, "create projects")
        project = Project(id=uuid.uuid7(), slug=data.slug, display_name=data.display_name)
        self.session.add(project)
        self.session.add(shared_workspace(project.id))
        try:
            # Saved as "provisioning" first, so a crash during provisioning leaves a
            # visible row that can be retried, not an invisible half-made project.
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Slug '{data.slug}' is already taken") from None
        await self._provision(project)
        return project

    async def retry(self, slug: str) -> Project:
        # Finishing a create, so as for create.
        require_platform_admin(self.principal, "retry creating a project")
        project = await self.get(slug)
        # "provisioning" is allowed too: a row stuck there means the process stopped
        # mid-way. Running provisioning twice is safe because the catalog server call is idempotent.
        if project.status == ProjectStatus.ACTIVE:
            raise ConflictError(f"Project '{slug}' is already active")
        project.status = ProjectStatus.PROVISIONING
        project.status_message = None
        await self.session.commit()
        await self._provision(project)
        return project

    async def rename(self, slug: str, data: ProjectUpdate) -> Project:
        # Only our display name changes. The catalog server project is named after the slug,
        # which never changes, so nothing needs to be synced.
        project = await find_project(self.session, self.principal, slug, owner=True)
        project.display_name = data.display_name
        await self.session.commit()
        return project

    async def delete(self, slug: str, confirm_slug: str) -> None:
        if confirm_slug != slug:
            raise InvalidRequestError("confirm_slug must match the project slug")
        require_platform_admin(self.principal, "delete projects")
        project = await self.get(slug)
        # Catalogs hold data, so they are deleted one by one, never as a side effect.
        if await self.session.scalar(select(exists().where(Catalog.project_id == project.id))):
            raise ConflictError(f"Project '{slug}' still has catalogs. Delete them first.")
        # Catalog server first: if it fails, the row stays and the delete can be repeated.
        # CatalogServerError propagates and becomes a 502 response.
        await self.catalog_server.delete_project(project.id)
        await self.session.delete(project)
        await self.session.commit()

    async def _provision(self, project: Project) -> None:
        try:
            server_project_id = await self.catalog_server.create_project(project.id, project.slug)
        except CatalogServerError as exc:
            project.status = ProjectStatus.FAILED
            project.status_message = str(exc)
        else:
            project.catalog_server_project_id = server_project_id
            project.status = ProjectStatus.ACTIVE
        await self.session.commit()
