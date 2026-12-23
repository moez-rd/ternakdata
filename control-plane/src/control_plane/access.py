"""Access rules, checked by the services, so the API and the MCP server share them.

Three roles:

- platform admin (a flag on the user): registers users, creates and deletes projects, and
  may do everything in every project;
- project owner: manages the project's members and groups, service accounts, their tokens and
  who may use them, settings, catalogs and the grants on them, connections, ingestions,
  transformations, jobs, query endpoints and collections (their endpoints and consumers).
  Reads and writes every catalog;
- project member: explores and queries with SQL the catalogs, namespaces and tables that
  grants let them read (grants/access.py), works with the volumes, files and namespaces that
  their grants reach, calls the project's query endpoints, views definitions and service
  accounts, works with files of workspaces and adds some of their own, starts runs with
  default parameters, runs jobs and cancels runs. A
  service account is always one, of its project.

Use permission on a service account lets a member do more with the targets that run as it:
publish the code of a transformation or a job's script, start runs with any parameters, and see
the details of runs (runs/details.py). Owners have it on every account of the project, and give
it to members; an account has it on itself.

A project someone is not a member of does not exist for them: they get "not found",
so they cannot even learn which projects there are.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.errors import ForbiddenError, NotFoundError
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.projects.models import Project
from control_plane.service_accounts.models import UsePermission
from control_plane.users.models import User


async def find_project(
    session: AsyncSession, principal: Principal, project_id: str, *, owner: bool = False
) -> Project:
    """The project, if the caller is a member of it (an owner, with `owner=True`)."""
    project = await session.scalar(select(Project).where(Project.short_id == project_id))
    if project is None:
        raise NotFoundError(f"Project '{project_id}' not found")
    if principal.is_platform_admin:
        return project
    role = await _role(session, principal, project.id)
    if role is None:
        raise NotFoundError(f"Project '{project_id}' not found")
    if owner and role != ProjectRole.OWNER:
        raise ForbiddenError(f"Only owners of project '{project.display_name}' can do this")
    return project


async def is_owner(session: AsyncSession, principal: Principal, project_id: uuid.UUID) -> bool:
    """Whether the caller may do in the project what its owners may."""
    return (
        principal.is_platform_admin
        or await _role(session, principal, project_id) == ProjectRole.OWNER
    )


async def _role(
    session: AsyncSession, principal: Principal, project_id: uuid.UUID
) -> ProjectRole | None:
    return await session.scalar(
        select(ProjectMember.role).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == principal.user_id
        )
    )


@dataclass(frozen=True)
class UsableAccounts:
    """The service accounts of a project that the caller has use permission on."""

    every: bool = False
    ids: frozenset[uuid.UUID] = field(default_factory=frozenset)

    def __contains__(self, account_id: uuid.UUID) -> bool:
        return self.every or account_id in self.ids


async def usable_accounts(
    session: AsyncSession, principal: Principal, project_id: uuid.UUID
) -> UsableAccounts:
    if await is_owner(session, principal, project_id):
        return UsableAccounts(every=True)
    given = await session.scalars(
        select(UsePermission.account_id).where(
            UsePermission.project_id == project_id, UsePermission.user_id == principal.user_id
        )
    )
    itself = () if principal.user_id is None else (principal.user_id,)
    return UsableAccounts(ids=frozenset((*given, *itself)))


async def require_use(
    session: AsyncSession, principal: Principal, account: User, action: str
) -> None:
    """Refuses the caller, a member of the account's project, without use permission on it."""
    assert account.project_id is not None
    if account.id not in await usable_accounts(session, principal, account.project_id):
        raise ForbiddenError(
            f"Only people who may use service account '{account.name}' can {action}"
        )


def require_platform_admin(principal: Principal, action: str) -> None:
    if not principal.is_platform_admin:
        raise ForbiddenError(f"Only platform admins can {action}")
