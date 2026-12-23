import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, NameTakenError, NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.ids import NamedRef, new_id
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.members.schemas import MemberRead
from control_plane.members.service import join_project, member_read
from control_plane.projects.models import Project
from control_plane.service_accounts.models import ServiceAccountToken, UsePermission
from control_plane.service_accounts.schemas import (
    CollectionAccess,
    ServiceAccountCreate,
    ServiceAccountDetail,
    ServiceAccountUpdate,
    TokenCreate,
    TokenCreated,
)
from control_plane.service_accounts.tokens import new_token, token_hash
from control_plane.sharing.models import Collection, CollectionConsumer, QueryEndpoint
from control_plane.targets.models import Target
from control_plane.targets.schemas import TargetRead
from control_plane.users.models import User


class ServiceAccountService:
    """A project's service accounts and the tokens Ternakdata issues them.

    Every member sees the accounts and who has use permission on them; only owners change
    them, give and take use permission, and see their tokens. An
    account is a member of its project for as long as it exists, never an owner. A new one
    reads and writes no data until a grant gives it some (grants/). Owners of any project may
    give it a collection, by its id.
    """

    def __init__(self, session: AsyncSession, applier: AccessApplier, principal: Principal) -> None:
        self.session = session
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[User]:
        project = await find_project(self.session, self.principal, project_id)
        return (
            await self.session.scalars(
                select(User).where(User.project_id == project.id).order_by(User.name)
            )
        ).all()

    async def create(self, project_id: str, data: ServiceAccountCreate) -> User:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self._check_free(project.id, data.name)
        user = User(id=await new_id(self.session, User), name=data.name, project_id=project.id)
        self.session.add(user)
        await self._flush()
        await join_project(self.session, project.id, user.id, ProjectRole.MEMBER)
        await self.session.commit()
        return user

    async def get(self, project_id: str, account_id: str) -> ServiceAccountDetail:
        user = await self._get(project_id, account_id)
        given = await self.session.execute(
            select(Project, Collection)
            .join(Collection, Collection.project_id == Project.id)
            .join(CollectionConsumer, CollectionConsumer.collection_id == Collection.id)
            .where(CollectionConsumer.user_id == user.id)
            .order_by(func.lower(Project.display_name), func.lower(Collection.display_name))
        )
        return ServiceAccountDetail(
            id=user.short_id,
            name=user.name or "",
            enabled=user.enabled,
            created_at=user.created_at,
            targets=[TargetRead.of(target) for target in await self._targets(user)],
            endpoints=[NamedRef.model_validate(e) for e in await self._endpoints(user)],
            collections=[
                CollectionAccess(
                    project=NamedRef.model_validate(project),
                    collection=NamedRef.model_validate(collection),
                )
                for project, collection in given
            ],
        )

    async def update(self, project_id: str, account_id: str, data: ServiceAccountUpdate) -> User:
        """Renames, disables or enables it. Its access is bound to its id, so nothing it may
        reach changes."""
        user = await self._get(project_id, account_id, owner=True)
        if data.name is not None and data.name != user.name:
            await self._check_free(user.project_id, data.name)
            user.name = data.name
        if data.enabled is not None:
            user.enabled = data.enabled
        await self._flush()
        await self.session.commit()
        return user

    async def delete(self, project_id: str, account_id: str) -> None:
        """Deletes it: its tokens, its membership, its grants and the collections given to it
        go with it at once (CASCADE). Refused while a target or a query endpoint runs as it."""
        user = await self._get(project_id, account_id, owner=True)
        uses = [f"{t.kind.value} '{t.display_name}'" for t in await self._targets(user)]
        uses += [f"query endpoint '{e.display_name}'" for e in await self._endpoints(user)]
        if uses:
            raise ConflictError(
                f"Service account '{user.name}' cannot be deleted while these run as it: "
                f"{', '.join(uses)}. Pick another account for them first"
            )
        project = await self.session.get_one(Project, user.project_id)
        await self.applier.lock()
        await self.session.delete(user)
        try:
            await self.applier.commit_members(project.id, leaving=user)
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                "Something was set to run as it meanwhile: pick another account for it first"
            ) from None

    async def list_users(self, project_id: str, account_id: str) -> Sequence[MemberRead]:
        """The members given use permission on it. Owners have it without being listed."""
        account = await self._get(project_id, account_id)
        project = await self.session.get_one(Project, account.project_id)
        rows = await self.session.execute(
            select(ProjectMember, User)
            .join(User, User.id == ProjectMember.user_id)
            .join(
                UsePermission,
                (UsePermission.user_id == ProjectMember.user_id)
                & (UsePermission.project_id == ProjectMember.project_id),
            )
            .where(UsePermission.account_id == account.id)
            .order_by(UsePermission.created_at, UsePermission.user_id)
        )
        return [member_read(project, member, user) for member, user in rows]

    async def add_user(self, project_id: str, account_id: str, user_id: uuid.UUID) -> None:
        """Gives a member use permission on it. Again changes nothing."""
        account = await self._get(project_id, account_id, owner=True)
        member = await self.session.get(ProjectMember, (account.project_id, user_id))
        if member is None:
            raise NotFoundError(f"User '{user_id}' is not a member of project '{project_id}'")
        if member.role == ProjectRole.OWNER:
            raise ConflictError("Owners may use every service account of the project already")
        if user_id == account.id:
            raise ConflictError("A service account may use itself already")
        await self.session.execute(
            insert(UsePermission)
            .values(account_id=account.id, user_id=user_id, project_id=account.project_id)
            .on_conflict_do_nothing()
        )
        await self.session.commit()

    async def remove_user(self, project_id: str, account_id: str, user_id: uuid.UUID) -> None:
        """Takes it away again, at once."""
        account = await self._get(project_id, account_id, owner=True)
        await self.session.execute(
            delete(UsePermission).where(
                UsePermission.account_id == account.id, UsePermission.user_id == user_id
            )
        )
        await self.session.commit()

    async def list_tokens(self, project_id: str, account_id: str) -> Sequence[ServiceAccountToken]:
        user = await self._get(project_id, account_id, owner=True)
        return (
            await self.session.scalars(
                select(ServiceAccountToken)
                .where(ServiceAccountToken.user_id == user.id)
                .order_by(ServiceAccountToken.created_at.desc(), ServiceAccountToken.id)
            )
        ).all()

    async def create_token(
        self, project_id: str, account_id: str, data: TokenCreate
    ) -> TokenCreated:
        user = await self._get(project_id, account_id, owner=True)
        token = new_token()
        expires_at = (
            None
            if data.expires_in_days is None
            else datetime.now(UTC) + timedelta(days=data.expires_in_days)
        )
        row = ServiceAccountToken(
            user_id=user.id,
            name=data.name,
            prefix=token[:12],
            token_hash=token_hash(token),
            created_by=self.principal.user_id,
            expires_at=expires_at,
        )
        self.session.add(row)
        await self.session.commit()
        return TokenCreated(
            id=row.id,
            name=row.name,
            prefix=row.prefix,
            created_at=row.created_at,
            expires_at=row.expires_at,
            last_used_at=row.last_used_at,
            revoked_at=row.revoked_at,
            token=token,
        )

    async def revoke_token(self, project_id: str, account_id: str, token_id: uuid.UUID) -> None:
        """Revokes it at once. It stays in the list, as revoked."""
        user = await self._get(project_id, account_id, owner=True)
        row = await self.session.get(ServiceAccountToken, token_id)
        if row is None or row.user_id != user.id:
            raise NotFoundError(f"Token '{token_id}' not found")
        if row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            await self.session.commit()

    async def _get(self, project_id: str, account_id: str, *, owner: bool = False) -> User:
        project = await find_project(self.session, self.principal, project_id, owner=owner)
        user = await self.session.scalar(
            select(User).where(User.project_id == project.id, User.short_id == account_id)
        )
        if user is None:
            raise NotFoundError(f"Service account '{account_id}' not found")
        return user

    async def _targets(self, user: User) -> Sequence[Target]:
        """The targets that run as it, by name."""
        return (
            await self.session.scalars(
                select(Target)
                .where(Target.run_as_id == user.id)
                .order_by(func.lower(Target.display_name), Target.kind)
            )
        ).all()

    async def _endpoints(self, user: User) -> Sequence[QueryEndpoint]:
        """The query endpoints that run as it, by name."""
        return (
            await self.session.scalars(
                select(QueryEndpoint)
                .where(QueryEndpoint.run_as_id == user.id)
                .order_by(func.lower(QueryEndpoint.display_name))
            )
        ).all()

    async def _check_free(self, project_id: uuid.UUID | None, name: str) -> None:
        taken = select(User.id).where(User.project_id == project_id, User.name == name)
        if await self.session.scalar(taken):
            raise NameTakenError(
                f"Another service account is named '{name}': choose another name", field="name"
            )

    async def _flush(self) -> None:
        """Writes a new or changed name."""
        try:
            await self.session.flush()
        except IntegrityError:
            # Two requests taking the same name at once.
            await self.session.rollback()
            raise NameTakenError(
                "The name was taken meanwhile: choose another name", field="name"
            ) from None
