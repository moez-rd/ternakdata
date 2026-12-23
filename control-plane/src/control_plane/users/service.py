import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.members.models import ProjectMember
from control_plane.users.models import User
from control_plane.users.schemas import UserCreate, UserUpdate


async def find_or_register(session: AsyncSession, email: str) -> User:
    """The person with this email, registered now if they are not yet: they can then log in
    with an IdP account whose verified email is this one. Not committed."""
    user = await session.scalar(select(User).where(User.email == email))
    if user is None:
        user = User(email=email)
        session.add(user)
    return user


class UserService:
    """Registered people. Platform admins only. Service accounts are in service_accounts.

    A platform admin reads every catalog, and may do everything on the catalog server too:
    that is given and taken there in the same request, or later if it is down
    (grants/applier.py).
    """

    def __init__(
        self,
        session: AsyncSession,
        applier: AccessApplier,
        principal: Principal,
    ) -> None:
        self.session = session
        self.applier = applier
        self.principal = principal

    async def list(self) -> Sequence[User]:
        require_platform_admin(self.principal, "manage users")
        return (
            await self.session.scalars(
                select(User).where(User.email.is_not(None)).order_by(User.created_at, User.id)
            )
        ).all()

    async def create(self, data: UserCreate) -> User:
        require_platform_admin(self.principal, "manage users")
        await self.applier.lock()
        user = await find_or_register(self.session, data.email)
        if user not in self.session.new:
            raise ConflictError("This user is already registered")
        user.is_platform_admin = data.is_platform_admin
        try:
            if user.is_platform_admin:
                await self.applier.commit_platform_admins()
            else:
                await self.session.commit()
        except IntegrityError:
            # Two requests registering the same user at once.
            await self.session.rollback()
            raise ConflictError("This user is already registered") from None
        return user

    async def update(self, user_id: uuid.UUID, data: UserUpdate) -> User:
        user = await self._get(user_id)
        if user.id == self.principal.user_id and not data.is_platform_admin:
            # Someone has to stay able to manage users.
            raise ConflictError("You cannot take away your own platform admin role")
        losing = [user.id] if user.is_platform_admin and not data.is_platform_admin else []
        user.is_platform_admin = data.is_platform_admin
        await self.applier.commit_platform_admins(losing=losing)
        return user

    async def delete(self, user_id: uuid.UUID) -> None:
        user = await self._get(user_id)
        if user.id == self.principal.user_id:
            raise ConflictError("You cannot remove yourself")
        projects = await self.session.scalars(
            select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        )
        joined = projects.all()
        objects = await self.applier.granted_to(user.id)
        # Their memberships, grants, console sessions and connected apps go with them (CASCADE).
        await self.session.delete(user)
        if user.is_platform_admin:
            await self.applier.commit_platform_admins(*joined, objects=objects)
        else:
            await self.applier.commit_members(*joined, objects=objects)

    async def _get(self, user_id: uuid.UUID) -> User:
        """A registered person, for a change of them."""
        require_platform_admin(self.principal, "manage users")
        await self.applier.lock()
        user = await self.session.get(User, user_id)
        if user is None or user.is_service_account:
            raise NotFoundError(f"User '{user_id}' not found")
        return user
