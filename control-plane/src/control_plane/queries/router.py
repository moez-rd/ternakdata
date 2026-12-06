from fastapi import APIRouter

from control_plane.deps import QueryServiceDep
from control_plane.queries.schemas import QueryResultRead, QueryRun

router = APIRouter(prefix="/projects/{project_slug}/query", tags=["queries"])


@router.post("")
async def run_query(project_slug: str, data: QueryRun, service: QueryServiceDep) -> QueryResultRead:
    result = await service.run(project_slug, data.sql, data.max_rows)
    return QueryResultRead.model_validate(result)
