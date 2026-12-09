import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_platform_admin
from control_plane.auth.principal import Principal
from control_plane.endpoints.models import Endpoint, EndpointConsumer
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.members.models import ProjectMember
from control_plane.projects.models import Project
from control_plane.service_accounts.models import ServiceAccountToken
from control_plane.service_accounts.schemas import (
    EndpointAccess,
    ProjectAccess,
    ServiceAccountCreate,
    ServiceAccountDetail,
    ServiceAccountUpdate,
    TokenCreate,
    TokenCreated,
)
from control_plane.service_accounts.tokens import new_token, token_hash
from control_plane.users.models import User


class ServiceAccountService:
    """Service accounts and the tokens Ternakdata issues them. Platform admins only.

    Project owners give a service account access by adding it, by name, to their
    project's members or to an endpoint's consumers.
    """

    def __init__(self, session: AsyncSession, principal: Principal, issuer: str | None) -> None:
        self.session = session
        self.principal = principal
        self.issuer = issuer

    async def list(self) -> Sequence[User]:
        self._require_admin()
        return (
            await self.session.scalars(select(User).where(User.email.is_(None)).order_by(User.name))
        ).all()

    async def create(self, data: ServiceAccountCreate) -> User:
        self._require_admin()
        if data.subject is not None and self.issuer is None:
            raise InvalidRequestError("A subject only means something with an IdP configured")
        await self._name_free(data.name)
        if data.subject is not None and await self.session.scalar(
            select(User.id).where(User.issuer == self.issuer, User.subject == data.subject)
        ):
            raise ConflictError(f"A user with the subject '{data.subject}' is already registered")
        user = User(
            name=data.name,
            issuer=self.issuer if data.subject is not None else None,
            subject=data.subject,
        )
        self.session.add(user)
        await self._commit()
        return user

    async def get(self, account_id: uuid.UUID) -> ServiceAccountDetail:
        user = await self._get(account_id)
        projects = await self.session.execute(
            select(Project.slug, ProjectMember.role)
            .join(ProjectMember, ProjectMember.project_id == Project.id)
            .where(ProjectMember.user_id == user.id)
            .order_by(Project.slug)
        )
        endpoints = await self.session.execute(
            select(Project.slug, Endpoint.slug)
            .join(Endpoint, Endpoint.project_id == Project.id)
            .join(EndpointConsumer, EndpointConsumer.endpoint_id == Endpoint.id)
            .where(EndpointConsumer.user_id == user.id)
            .order_by(Project.slug, Endpoint.slug)
        )
        return ServiceAccountDetail(
            id=user.id,
            name=user.name or "",
            subject=user.subject,
            created_at=user.created_at,
            projects=[ProjectAccess(project=p, role=r) for p, r in projects],
            endpoints=[EndpointAccess(project=p, endpoint=e) for p, e in endpoints],
        )

    async def update(self, account_id: uuid.UUID, data: ServiceAccountUpdate) -> User:
        """Renames it. Its access is bound to its id, so nothing it may reach changes."""
        user = await self._get(account_id)
        if data.name != user.name:
            await self._name_free(data.name)
        user.name = data.name
        await self._commit()
        return user

    async def delete(self, account_id: uuid.UUID) -> None:
        """Deletes it: its tokens, memberships and endpoint access go with it at once."""
        user = await self._get(account_id)
        await self.session.delete(user)
        await self.session.commit()

    async def list_tokens(self, account_id: uuid.UUID) -> Sequence[ServiceAccountToken]:
        user = await self._get(account_id)
        return (
            await self.session.scalars(
                select(ServiceAccountToken)
                .where(ServiceAccountToken.user_id == user.id)
                .order_by(ServiceAccountToken.created_at.desc(), ServiceAccountToken.id)
            )
        ).all()

    async def create_token(self, account_id: uuid.UUID, data: TokenCreate) -> TokenCreated:
        user = await self._get(account_id)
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

    async def revoke_token(self, account_id: uuid.UUID, token_id: uuid.UUID) -> None:
        """Revokes it at once. It stays in the list, as revoked."""
        user = await self._get(account_id)
        row = await self.session.get(ServiceAccountToken, token_id)
        if row is None or row.user_id != user.id:
            raise NotFoundError(f"Token '{token_id}' not found")
        if row.revoked_at is None:
            row.revoked_at = datetime.now(UTC)
            await self.session.commit()

    async def _get(self, account_id: uuid.UUID) -> User:
        self._require_admin()
        user = await self.session.get(User, account_id)
        if user is None or not user.is_service_account:
            raise NotFoundError(f"Service account '{account_id}' not found")
        return user

    def _require_admin(self) -> None:
        require_platform_admin(self.principal, "manage service accounts")

    async def _name_free(self, name: str) -> None:
        if await self.session.scalar(select(User.id).where(User.name == name)):
            raise ConflictError(f"The name '{name}' is taken")

    async def _commit(self) -> None:
        try:
            await self.session.commit()
        except IntegrityError:
            # Two requests taking the same name or subject at once.
            await self.session.rollback()
            raise ConflictError("The name or subject was taken meanwhile") from None
