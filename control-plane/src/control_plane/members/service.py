import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.ids import NamedRef
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.members.schemas import MemberAdd, MemberRead, MemberUpdate
from control_plane.projects.models import Project
from control_plane.users.models import User
from control_plane.users.schemas import ServiceAccountRef
from control_plane.users.service import find_or_register
from control_plane.workspaces.service import private_workspace


async def join_project(
    session: AsyncSession, project_id: uuid.UUID, user_id: uuid.UUID, role: ProjectRole
) -> ProjectMember:
    """Makes a user a member, with a private workspace. Not committed."""
    # Leaving the project takes it away again (a cascade from the membership).
    workspace = await private_workspace(session, project_id, user_id)
    member = ProjectMember(project_id=project_id, user_id=user_id, role=role)
    session.add_all([member, workspace])
    return member


class MemberService:
    """Who is in a project. Every member sees the list; only owners change it.

    Adding someone who is not registered yet registers them: this is how people are
    invited to a project. A service account is a member for as long as it exists.

    A change of who is in the project, or owns it, reaches the catalog server in the same
    request, or later if it is down (grants/applier.py).
    """

    def __init__(self, session: AsyncSession, applier: AccessApplier, principal: Principal) -> None:
        self.session = session
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[MemberRead]:
        project = await find_project(self.session, self.principal, project_id)
        rows = await self.session.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .where(ProjectMember.project_id == project.id)
            .order_by(ProjectMember.created_at, ProjectMember.user_id)
        )
        return [member_read(project, member, user) for member, user in rows]

    async def add(self, project_id: str, data: MemberAdd) -> MemberRead:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        name = project.display_name
        await self.applier.lock()
        user = await find_or_register(self.session, data.email)
        await self.session.flush()
        if await self.session.get(ProjectMember, (project.id, user.id)) is not None:
            raise ConflictError(f"Already a member of project '{name}'")
        member = await join_project(self.session, project.id, user.id, data.role)
        try:
            await self.applier.commit_members(project.id)
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(f"Already a member of project '{name}'") from None
        return member_read(project, member, user)

    async def update(self, project_id: str, user_id: uuid.UUID, data: MemberUpdate) -> MemberRead:
        project, member, user = await self._get(project_id, user_id)
        if data.role != ProjectRole.OWNER:
            await self._keep_an_owner(project, member)
        was_owner = member.role == ProjectRole.OWNER
        member.role = data.role
        losing = [user.id] if was_owner and data.role != ProjectRole.OWNER else []
        await self.applier.commit_members(project.id, losing=losing)
        return member_read(project, member, user)

    async def remove(self, project_id: str, user_id: uuid.UUID) -> None:
        project, member, _ = await self._get(project_id, user_id)
        await self._keep_an_owner(project, member)
        # Those on other projects' catalogs stay: applying them again changes nothing.
        objects = await self.applier.granted_to(user_id)
        await self.session.delete(member)
        await self.applier.commit_members(project.id, objects=objects, losing=[user_id])

    async def _get(
        self, project_id: str, user_id: uuid.UUID
    ) -> tuple[Project, ProjectMember, User]:
        """A person of the project, for a change of their membership."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        member = await self.session.get(ProjectMember, (project.id, user_id))
        user = await self.session.get(User, user_id)
        if member is None or user is None:
            raise NotFoundError(f"User '{user_id}' is not a member of project '{project_id}'")
        if user.is_service_account:
            raise ConflictError(
                "A service account is always a member of its project. "
                "To take it out, delete the service account."
            )
        return project, member, user

    async def _keep_an_owner(self, project: Project, leaving: ProjectMember) -> None:
        """Refuses to take away the project's last owner: nobody could manage it then."""
        if leaving.role != ProjectRole.OWNER:
            return
        owners = (
            await self.session.scalars(
                select(ProjectMember.user_id).where(
                    ProjectMember.project_id == project.id,
                    ProjectMember.role == ProjectRole.OWNER,
                )
            )
        ).all()
        if len(owners) <= 1:
            raise ConflictError("A project needs an owner. Make someone else owner first.")


def member_read(project: Project, member: ProjectMember, user: User) -> MemberRead:
    return MemberRead(
        user_id=user.id,
        email=user.email,
        service_account=(
            None
            if user.name is None
            else ServiceAccountRef(
                id=user.short_id, name=user.name, project=NamedRef.model_validate(project)
            )
        ),
        display_name=user.display_name,
        picture=user.picture,
        pending=user.pending,
        role=member.role,
    )
