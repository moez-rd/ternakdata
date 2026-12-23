import logging
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog
from control_plane.errors import NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.grants.models import Grant, ReceiverKind
from control_plane.grants.schemas import GrantGive
from control_plane.ids import new_id
from control_plane.issuer.subjects import Access

logger = logging.getLogger(__name__)


async def new_grant(
    session: AsyncSession, principal: Principal, catalog: Catalog, access: Access
) -> Grant:
    """`access` on `catalog` for all people of its project, given by the caller. Not
    committed."""
    grant = Grant(
        id=await new_id(session, Grant),
        project_id=catalog.project_id,
        receiver=ReceiverKind.ALL_PEOPLE,
        catalog_id=catalog.id,
        access=access,
        given_by_id=principal.user_id,
    )
    session.add(grant)
    return grant


def log_given(principal: Principal, catalog: Catalog, access: Access) -> None:
    logger.info(
        "%s gave all people %s on catalog %s (%s)",
        principal.username,
        access,
        catalog.sql_name,
        catalog.id,
    )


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
                .order_by(func.lower(Catalog.display_name), Grant.given_at, Grant.id)
            )
        ).all()

    async def give(self, project_id: str, data: GrantGive) -> Grant:
        """Gives the receiver the access. One it has already stays as it is."""
        project = await find_project(self.session, self.principal, project_id, owner=True)
        await self.applier.lock()
        name = data.object.catalog
        catalog = await self.session.scalar(
            select(Catalog).where(Catalog.project_id == project.id, Catalog.sql_name == name)
        )
        if catalog is None:
            raise NotFoundError(f"Catalog '{name}' not found in project '{project_id}'")
        grant = await self.session.scalar(
            select(Grant).where(
                Grant.catalog_id == catalog.id, Grant.receiver == data.receiver.kind
            )
        )
        if grant is not None:
            return grant
        grant = await new_grant(self.session, self.principal, catalog, data.access)
        await self.applier.commit_catalog(catalog)
        log_given(self.principal, catalog, data.access)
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
        catalog, access = grant.catalog, grant.access
        await self.session.delete(grant)
        await self.applier.commit_catalog(catalog)
        logger.info(
            "%s took %s on catalog %s (%s) from all people",
            self.principal.username,
            access,
            catalog.sql_name,
            catalog.id,
        )
