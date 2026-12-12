import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.issuer.subjects import admin_subject
from control_plane.ports import CatalogServer
from control_plane.users.models import User, default_name
from control_plane.users.schemas import UserCreate, UserRef, UserUpdate


async def find_or_register(session: AsyncSession, ref: UserRef, issuer: str | None) -> User:
    """The user `ref` names, registered now if they are not yet. Not committed.

    `issuer` is the IdP's: a subject only means something together with it. A service
    account registered by subject gets a name made from it, until its first call brings
    its IdP username (users.admission).
    """
    if ref.name is not None:
        user = await session.scalar(select(User).where(User.name == ref.name))
        if user is None:
            raise NotFoundError(f"No service account named '{ref.name}'")
        return user
    if ref.email is not None:
        user = await session.scalar(select(User).where(User.email == ref.email))
        if user is None:
            user = User(email=ref.email)
            session.add(user)
        return user
    if issuer is None:
        raise InvalidRequestError("Users can only be registered by subject with an IdP configured")
    user = await session.scalar(
        select(User).where(User.issuer == issuer, User.subject == ref.subject)
    )
    if user is None:
        assert ref.subject is not None  # one of email, name or subject
        user = User(issuer=issuer, subject=ref.subject, name=default_name(ref.subject))
        session.add(user)
    return user


class UserService:
    """Registered people. Platform admins only. Service accounts are in service_accounts.

    A platform admin may do everything on the catalog server too: the role is granted
    and revoked there in the same request, which fails if the catalog server does.
    """

    def __init__(
        self,
        session: AsyncSession,
        principal: Principal,
        issuer: str | None,
        catalog_server: CatalogServer,
    ) -> None:
        self.session = session
        self.principal = principal
        self.issuer = issuer
        self.catalog_server = catalog_server

    async def list(self) -> Sequence[User]:
        require_platform_admin(self.principal, "manage users")
        return (
            await self.session.scalars(
                select(User).where(User.email.is_not(None)).order_by(User.created_at, User.id)
            )
        ).all()

    async def create(self, data: UserCreate) -> User:
        require_platform_admin(self.principal, "manage users")
        user = await find_or_register(self.session, UserRef(email=data.email), self.issuer)
        if user not in self.session.new:
            raise ConflictError("This user is already registered")
        user.is_platform_admin = data.is_platform_admin
        await self._flush()
        if user.is_platform_admin:
            await self.catalog_server.set_operator(admin_subject(user.id), True)
        await self._commit()
        return user

    async def update(self, user_id: uuid.UUID, data: UserUpdate) -> User:
        user = await self._get(user_id)
        if user.id == self.principal.user_id and not data.is_platform_admin:
            # Someone has to stay able to manage users.
            raise ConflictError("You cannot take away your own platform admin role")
        user.is_platform_admin = data.is_platform_admin
        await self.catalog_server.set_operator(admin_subject(user.id), user.is_platform_admin)
        await self._commit()
        return user

    async def delete(self, user_id: uuid.UUID) -> None:
        user = await self._get(user_id)
        if user.id == self.principal.user_id:
            raise ConflictError("You cannot remove yourself")
        if user.is_platform_admin:
            await self.catalog_server.set_operator(admin_subject(user.id), False)
        # Their memberships and console sessions go with them (ON DELETE CASCADE).
        await self.session.delete(user)
        await self.session.commit()

    async def _get(self, user_id: uuid.UUID) -> User:
        require_platform_admin(self.principal, "manage users")
        user = await self.session.get(User, user_id)
        if user is None or user.is_service_account:
            raise NotFoundError(f"User '{user_id}' not found")
        return user

    async def _flush(self) -> None:
        """Gives a new user its id, before the catalog server needs it."""
        try:
            await self.session.flush()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError("This user is already registered") from None

    async def _commit(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError:
            # Two requests registering the same user at once.
            await self.session.rollback()
            raise ConflictError("This user is already registered") from None
