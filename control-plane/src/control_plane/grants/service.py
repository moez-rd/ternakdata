import logging
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.errors import NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.grants.models import Grant
from control_plane.grants.schemas import (
    AllPeopleReceiver,
    GrantGive,
    PersonReceiver,
    ServiceAccountReceiver,
)
from control_plane.ids import new_id
from control_plane.issuer.subjects import Access
from control_plane.members.models import ProjectMember
from control_plane.projects.models import Project
from control_plane.users.models import User

logger = logging.getLogger(__name__)


async def new_grant(
    session: AsyncSession,
    principal: Principal,
    catalog: Catalog,
    access: Access,
    receiver: User | None = None,
) -> Grant:
    """`access` on `catalog` for a person or service account of its project, or for all its
    people (None), given by the caller. Not committed."""
    grant = Grant(
        id=await new_id(session, Grant),
        project_id=catalog.project_id,
        all_people=receiver is None,
        user_id=receiver.id if receiver else None,
        catalog_id=catalog.id,
        access=access,
        given_by_id=principal.user_id,
    )
    session.add(grant)
    return grant


def log_given(
    principal: Principal, catalog: Catalog, access: Access, receiver: User | None = None
) -> None:
    logger.info(
        "%s gave %s %s on catalog %s (%s)",
        principal.username,
        _name(receiver),
        access,
        catalog.sql_name,
        catalog.id,
    )


def _name(receiver: User | None) -> str:
    if receiver is None:
        return "all people"
    return receiver.email or f"service account {receiver.name}"


class GrantService:
    """The grants of a project. Only its owners, and platform admins, see and change them.

    A change works at once, also for tokens issued before; at most a query that already reads
    its tables finishes. While the catalog server refuses a change, nothing is changed.
    """

    def __init__(self, session: AsyncSession, applier: AccessApplier, principal: Principal) -> None:
        self.session = session
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[Grant]:
        project = await find_project(self.session, self.principal, project_id, owner=True)
        return (
            await self.session.scalars(
                select(Grant)
                .join(Catalog, Catalog.id == Grant.catalog_id)
                .where(Grant.project_id == project.id)
                # Oldest first, by id: a change of access moves given_at, but not the grant.
                .order_by(func.lower(Catalog.display_name), Grant.id)
            )
        ).all()

    async def give(self, project_id: str, data: GrantGive) -> Grant:
        """Gives the receiver the access, in place of what it has on the object. The same
        access again changes nothing."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        name = data.object.catalog
        catalog = await self.session.scalar(
            select(Catalog).where(Catalog.project_id == project.id, Catalog.sql_name == name)
        )
        if catalog is None:
            raise NotFoundError(f"Catalog '{name}' not found in project '{project_id}'")
        receiver = await self._receiver(project, data.receiver)
        grant = await self.session.scalar(
            select(Grant).where(
                Grant.catalog_id == catalog.id,
                Grant.user_id.is_(None) if receiver is None else Grant.user_id == receiver.id,
            )
        )
        lowered = False
        if grant is None:
            grant = await new_grant(self.session, self.principal, catalog, data.access, receiver)
        elif grant.access is data.access:
            return grant
        else:
            # Read is all that is less than write.
            lowered = data.access is Access.READ
            grant.access = data.access
            grant.given_by_id = self.principal.user_id
            grant.given_at = func.now()
        await self.applier.commit_catalogs(catalog, losing_write=receiver if lowered else None)
        log_given(self.principal, catalog, data.access, receiver)
        await self.session.refresh(grant)
        return grant

    async def take(self, project_id: str, grant_id: str) -> None:
        """Takes the grant away."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        grant = await self.session.scalar(
            select(Grant).where(Grant.project_id == project.id, Grant.short_id == grant_id)
        )
        if grant is None:
            raise NotFoundError(f"Grant '{grant_id}' not found")
        catalog, access, receiver = grant.catalog, grant.access, grant.user
        await self.session.delete(grant)
        await self.applier.commit_catalogs(
            catalog, losing_write=receiver if access is Access.WRITE else None
        )
        logger.info(
            "%s took %s on catalog %s (%s) from %s",
            self.principal.username,
            access,
            catalog.sql_name,
            catalog.id,
            _name(receiver),
        )

    async def _receiver(
        self,
        project: Project,
        receiver: AllPeopleReceiver | PersonReceiver | ServiceAccountReceiver,
    ) -> User | None:
        """The person or service account of the project; None for all people."""
        match receiver:
            case PersonReceiver(user_id=user_id):
                user = await self.session.scalar(
                    select(User)
                    .join(ProjectMember, ProjectMember.user_id == User.id)
                    .where(
                        ProjectMember.project_id == project.id,
                        User.id == user_id,
                        User.email.is_not(None),
                    )
                )
                if user is None:
                    raise NotFoundError(f"User '{user_id}' is not a person of the project")
                return user
            case ServiceAccountReceiver(id=account_id):
                account = await self.session.scalar(
                    select(User).where(User.project_id == project.id, User.short_id == account_id)
                )
                if account is None:
                    raise NotFoundError(f"Service account '{account_id}' not found")
                return account
            case _:
                return None
