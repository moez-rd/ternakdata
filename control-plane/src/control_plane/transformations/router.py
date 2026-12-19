from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import TransformationServiceDep
from control_plane.runs.schemas import RunRead
from control_plane.transformations.kinds.registry import TransformationRunRequest
from control_plane.transformations.schemas import (
    EnvironmentDetail,
    TransformationCreate,
    TransformationRead,
    TransformationUpdate,
    TransformationVersionBase,
    TransformationVersionDetail,
    TransformationVersionRead,
    VersionChangesRead,
    VersionFileRead,
    transformation_read,
)

router = APIRouter(prefix="/projects/{project_slug}/transformations", tags=["transformations"])


@router.get("")
async def list_transformations(
    project_slug: str, service: TransformationServiceDep
) -> list[TransformationRead]:
    return [transformation_read(t) for t in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_transformation(
    project_slug: str, data: TransformationCreate, service: TransformationServiceDep
) -> TransformationRead:
    return transformation_read(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_transformation(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> TransformationRead:
    return transformation_read(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_transformation(
    project_slug: str, slug: str, data: TransformationUpdate, service: TransformationServiceDep
) -> TransformationRead:
    return transformation_read(await service.update(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transformation(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> None:
    """Deletes the transformation and its runs. The tables and views it built stay."""
    await service.delete(project_slug, slug)


@router.post("/{slug}/versions", status_code=status.HTTP_201_CREATED)
async def publish_transformation(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> TransformationVersionRead:
    """Publishes the code's workspace folder as the next version, for owners: runs run it
    from then on, once its environment is built. 400 when its requirements.txt cannot be
    resolved with wheels, 409 when nothing changed since the latest version."""
    return TransformationVersionRead.model_validate(await service.publish(project_slug, slug))


@router.get("/{slug}/versions")
async def list_transformation_versions(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> list[TransformationVersionRead]:
    """The latest first."""
    return [
        TransformationVersionRead.model_validate(version)
        for version in await service.list_versions(project_slug, slug)
    ]


@router.get("/{slug}/versions/{number}")
async def get_transformation_version(
    project_slug: str, slug: str, number: int, service: TransformationServiceDep
) -> TransformationVersionDetail:
    version, files = await service.get_version(project_slug, slug, number)
    environment = version.environment
    return TransformationVersionDetail(
        **dict(TransformationVersionBase.model_validate(version)),
        environment=environment and EnvironmentDetail.model_validate(environment),
        files=[VersionFileRead.model_validate(file) for file in files],
    )


@router.get("/{slug}/changes")
async def get_transformation_changes(
    project_slug: str, slug: str, service: TransformationServiceDep
) -> VersionChangesRead:
    """What publishing now would change: the paths added, changed and removed since the
    latest version."""
    return VersionChangesRead.model_validate(await service.changes(project_slug, slug))


@router.post("/{slug}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_transformation_run(
    project_slug: str,
    slug: str,
    service: TransformationServiceDep,
    data: TransformationRunRequest | None = None,
) -> RunRead:
    """Queues a run, as the transformation's kind takes it: for dbt, a build of every node
    unless the body says otherwise. The orchestrator starts it; follow it with
    GET /projects/{project_slug}/runs/{run_id}."""
    parameters = data.model_dump(exclude_unset=True) if data is not None else {}
    return RunRead.model_validate(await service.start_run(project_slug, slug, parameters))


@router.get("/{slug}/runs")
async def list_transformation_runs(
    project_slug: str,
    slug: str,
    service: TransformationServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    return [RunRead.model_validate(r) for r in await service.list_runs(project_slug, slug, limit)]
