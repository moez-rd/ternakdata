from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from control_plane.deps import PipelineServiceDep
from control_plane.pipelines.schemas import PipelineCreate, PipelineRead, PipelineUpdate
from control_plane.runs.schemas import RunRead

router = APIRouter(prefix="/projects/{project_slug}/pipelines", tags=["pipelines"])


@router.get("")
async def list_pipelines(project_slug: str, service: PipelineServiceDep) -> list[PipelineRead]:
    return [PipelineRead.of(p) for p in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_pipeline(
    project_slug: str, data: PipelineCreate, service: PipelineServiceDep
) -> PipelineRead:
    return PipelineRead.of(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_pipeline(project_slug: str, slug: str, service: PipelineServiceDep) -> PipelineRead:
    return PipelineRead.of(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_pipeline(
    project_slug: str, slug: str, data: PipelineUpdate, service: PipelineServiceDep
) -> PipelineRead:
    return PipelineRead.of(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pipeline(project_slug: str, slug: str, service: PipelineServiceDep) -> None:
    """Deletes the pipeline and its runs. The tables it wrote stay."""
    await service.delete(project_slug, slug)


@router.post("/{slug}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(project_slug: str, slug: str, service: PipelineServiceDep) -> RunRead:
    """Starts a run in the background. Follow it with GET .../runs/{run_id}."""
    return RunRead.model_validate(await service.start_run(project_slug, slug))


@router.get("/{slug}/runs")
async def list_runs(
    project_slug: str,
    slug: str,
    service: PipelineServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    return [RunRead.model_validate(r) for r in await service.list_runs(project_slug, slug, limit)]


@router.get("/{slug}/runs/{run_id}")
async def get_run(
    project_slug: str, slug: str, run_id: UUID, service: PipelineServiceDep
) -> RunRead:
    return RunRead.model_validate(await service.get_run(project_slug, slug, run_id))
