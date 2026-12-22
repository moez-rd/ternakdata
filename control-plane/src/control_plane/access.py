"""Access rules, checked by the services, so the API and the MCP server share them.

Three roles:

- platform admin (a flag on the user): registers users, creates and deletes projects, and
  may do everything in every project;
- project owner: manages the project's members, service accounts and their tokens,
  settings, catalogs, volumes, connections, ingestions, transformations, jobs, query
  endpoints and collections (their endpoints and consumers);
- project member: explores catalogs and tables, works with the files of volumes, runs SQL
  queries, calls the project's query endpoints, views definitions and service accounts,
  and starts and cancels runs. A service account is always one, of its project.

A project someone is not a member of does not exist for them: they get "not found",
so they cannot even learn which projects there are.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.errors import ForbiddenError, NotFoundError
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.projects.models import Project


async def find_project(
    session: AsyncSession, principal: Principal, project_id: str, *, owner: bool = False
) -> Project:
    """The project, if the caller is a member of it (an owner, with `owner=True`)."""
    project = await session.scalar(select(Project).where(Project.short_id == project_id))
    if project is None:
        raise NotFoundError(f"Project '{project_id}' not found")
    if principal.is_platform_admin:
        return project
    role = await session.scalar(
        select(ProjectMember.role).where(
            ProjectMember.project_id == project.id, ProjectMember.user_id == principal.user_id
        )
    )
    if role is None:
        raise NotFoundError(f"Project '{project_id}' not found")
    if owner and role != ProjectRole.OWNER:
        raise ForbiddenError(f"Only owners of project '{project.display_name}' can do this")
    return project


def require_platform_admin(principal: Principal, action: str) -> None:
    if not principal.is_platform_admin:
        raise ForbiddenError(f"Only platform admins can {action}")
