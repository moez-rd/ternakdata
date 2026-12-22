from fastapi import APIRouter

from control_plane.deps import QueryServiceDep
from control_plane.queries.schemas import QueryResultRead, QueryRun

router = APIRouter(prefix="/projects/{project_id}/query", tags=["queries"])


@router.post("")
async def run_query(project_id: str, data: QueryRun, service: QueryServiceDep) -> QueryResultRead:
    result = await service.run(project_id, data.sql, data.max_rows)
    return QueryResultRead.model_validate(result)
