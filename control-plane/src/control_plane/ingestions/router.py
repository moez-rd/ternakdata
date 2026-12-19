from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import IngestionServiceDep
from control_plane.ingestions.schemas import IngestionCreate, IngestionRead, IngestionUpdate
from control_plane.runs.schemas import IngestionRunRequest, RunRead

router = APIRouter(prefix="/projects/{project_slug}/ingestions", tags=["ingestions"])


@router.get("")
async def list_ingestions(project_slug: str, service: IngestionServiceDep) -> list[IngestionRead]:
    return [IngestionRead.of(p) for p in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_ingestion(
    project_slug: str, data: IngestionCreate, service: IngestionServiceDep
) -> IngestionRead:
    return IngestionRead.of(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_ingestion(
    project_slug: str, slug: str, service: IngestionServiceDep
) -> IngestionRead:
    return IngestionRead.of(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_ingestion(
    project_slug: str, slug: str, data: IngestionUpdate, service: IngestionServiceDep
) -> IngestionRead:
    return IngestionRead.of(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ingestion(project_slug: str, slug: str, service: IngestionServiceDep) -> None:
    """Deletes the ingestion and its runs. The tables it wrote stay."""
    await service.delete(project_slug, slug)


@router.post("/{slug}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    project_slug: str,
    slug: str,
    service: IngestionServiceDep,
    data: IngestionRunRequest | None = None,
) -> RunRead:
    """Queues a run, of all the ingestion's tables unless the body names some. The
    orchestrator starts it; follow it with GET /projects/{project_slug}/runs/{run_id}."""
    parameters = data.model_dump(exclude_none=True) if data is not None else {}
    return RunRead.model_validate(await service.start_run(project_slug, slug, parameters))


@router.get("/{slug}/runs")
async def list_runs(
    project_slug: str,
    slug: str,
    service: IngestionServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    return [RunRead.model_validate(r) for r in await service.list_runs(project_slug, slug, limit)]
