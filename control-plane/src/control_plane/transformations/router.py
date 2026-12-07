from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from control_plane.deps import TransformationServiceDep
from control_plane.runs.schemas import RunRead
from control_plane.transformations.schemas import (
    TransformationCreate,
    TransformationRead,
    TransformationUpdate,
)

router = APIRouter(prefix="/projects/{project_slug}/transformations", tags=["transformations"])


@router.get("")
async def list_transformations(
    project_slug: str, service: TransformationServiceDep
) -> list[TransformationRead]:
    return [TransformationRead.of(t) for t in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_transformation(
    project_slug: str, data: TransformationCreate, service: TransformationServiceDep
) -> TransformationRead:
    return TransformationRead.of(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_transformation(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> TransformationRead:
    return TransformationRead.of(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_transformation(
    project_slug: str, slug: str, data: TransformationUpdate, service: TransformationServiceDep
) -> TransformationRead:
    return TransformationRead.of(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transformation(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> None:
    """Deletes the transformation and its runs. The tables and views it built stay."""
    await service.delete(project_slug, slug)


@router.post("/{slug}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_transformation_run(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> RunRead:
    """Starts a run (dbt build) in the background. Follow it with GET .../runs/{run_id}."""
    return RunRead.model_validate(await service.start_run(project_slug, slug))


@router.get("/{slug}/runs")
async def list_transformation_runs(
    project_slug: str,
    slug: str,
    service: TransformationServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    return [RunRead.model_validate(r) for r in await service.list_runs(project_slug, slug, limit)]


@router.get("/{slug}/runs/{run_id}")
async def get_transformation_run(
    project_slug: str, slug: str, run_id: UUID, service: TransformationServiceDep
) -> RunRead:
    return RunRead.model_validate(await service.get_run(project_slug, slug, run_id))
