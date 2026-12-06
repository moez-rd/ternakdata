from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.ports import QueryCatalog, QueryEngine, QueryResult
from control_plane.queries.statements import check_query


class QueryService:
    """Runs SQL for the caller (`principal`), on the active catalogs of one project.

    Every member of a project may query all of its catalogs. Only queries that read
    run here; see check_query.
    """

    def __init__(self, session: AsyncSession, engine: QueryEngine, principal: Principal) -> None:
        self.session = session
        self.engine = engine
        self.principal = principal

    async def run(self, project_slug: str, sql: str, max_rows: int) -> QueryResult:
        project = await find_project(self.session, self.principal, project_slug)
        catalogs = (
            await self.session.scalars(
                select(Catalog)
                .where(Catalog.project_id == project.id, Catalog.status == CatalogStatus.ACTIVE)
                .order_by(Catalog.slug)
            )
        ).all()
        check_query(sql, [catalog.slug for catalog in catalogs])
        return await self.engine.run(
            [QueryCatalog(c.slug, c.project_id, c.id) for c in catalogs], sql, max_rows
        )
