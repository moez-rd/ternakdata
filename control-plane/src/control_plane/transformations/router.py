from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import TransformationServiceDep
from control_plane.runs.schemas import RunRead
from control_plane.transformations.kinds.registry import TransformationRunRequest
from control_plane.transformations.models import Transformation
from control_plane.transformations.schemas import (
    TransformationCreate,
    TransformationRead,
    TransformationUpdate,
    transformation_read,
)
from control_plane.transformations.service import TransformationService
from control_plane.versions.schemas import (
    VersionChangesRead,
    VersionDetail,
    VersionRead,
    version_detail,
)

router = APIRouter(prefix="/projects/{project_id}/transformations", tags=["transformations"])


async def _read(
    service: TransformationService, project_id: str, transformation: Transformation
) -> TransformationRead:
    missing = await service.missing_grants([transformation])
    return transformation_read(
        transformation, await service.usable_accounts(project_id), missing[transformation.id]
    )


@router.get("")
async def list_transformations(
    project_id: str, service: TransformationServiceDep
) -> list[TransformationRead]:
    usable = await service.usable_accounts(project_id)
    transformations = await service.list(project_id)
    missing = await service.missing_grants(transformations)
    return [transformation_read(t, usable, missing[t.id]) for t in transformations]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_transformation(
    project_id: str, data: TransformationCreate, service: TransformationServiceDep
) -> TransformationRead:
    return await _read(service, project_id, await service.create(project_id, data))


@router.get("/{transformation_id}")
async def get_transformation(
    project_id: str, transformation_id: str, service: TransformationServiceDep
) -> TransformationRead:
    return await _read(service, project_id, await service.get(project_id, transformation_id))


@router.patch("/{transformation_id}")
async def update_transformation(
    project_id: str,
    transformation_id: str,
    data: TransformationUpdate,
    service: TransformationServiceDep,
) -> TransformationRead:
    transformation = await service.update(project_id, transformation_id, data)
    return await _read(service, project_id, transformation)


@router.delete("/{transformation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transformation(
    project_id: str, transformation_id: str, service: TransformationServiceDep
) -> None:
    """Deletes the transformation and its runs. The tables and views it built stay."""
    await service.delete(project_id, transformation_id)


@router.post("/{transformation_id}/versions", status_code=status.HTTP_201_CREATED)
async def publish_transformation(
    project_id: str, transformation_id: str, service: TransformationServiceDep
) -> VersionRead:
    """Publishes the code's workspace folder as the next version: runs run it from then on, once
    its environment is built. Needs use permission on the run-as account. 400 when its
    requirements.txt cannot be resolved with wheels, 409 when nothing changed since the latest
    version."""
    return VersionRead.model_validate(await service.publish(project_id, transformation_id))


@router.get("/{transformation_id}/versions")
async def list_transformation_versions(
    project_id: str, transformation_id: str, service: TransformationServiceDep
) -> list[VersionRead]:
    """The latest first."""
    return [
        VersionRead.model_validate(version)
        for version in await service.list_versions(project_id, transformation_id)
    ]


@router.get("/{transformation_id}/versions/{number}")
async def get_transformation_version(
    project_id: str, transformation_id: str, number: int, service: TransformationServiceDep
) -> VersionDetail:
    return version_detail(*await service.get_version(project_id, transformation_id, number))


@router.get("/{transformation_id}/changes")
async def get_transformation_changes(
    project_id: str, transformation_id: str, service: TransformationServiceDep
) -> VersionChangesRead:
    """What publishing now would change: the paths added, changed and removed since the
    latest version."""
    return VersionChangesRead.model_validate(await service.changes(project_id, transformation_id))


@router.post("/{transformation_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_transformation_run(
    project_id: str,
    transformation_id: str,
    service: TransformationServiceDep,
    data: TransformationRunRequest | None = None,
) -> RunRead:
    """Queues a run, as the transformation's kind takes it: for dbt, a build of every node
    unless the body says otherwise. A body that asks for anything but the defaults, or a
    parameter without a default, needs use permission on the run-as account. The orchestrator
    starts it; follow it with GET /projects/{project_id}/runs/{run_id}."""
    parameters = data.model_dump(exclude_unset=True) if data is not None else {}
    run = await service.start_run(project_id, transformation_id, parameters)
    return RunRead.of(run, await service.usable_accounts(project_id))


@router.get("/{transformation_id}/runs")
async def list_transformation_runs(
    project_id: str,
    transformation_id: str,
    service: TransformationServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    usable = await service.usable_accounts(project_id)
    return [
        RunRead.of(r, usable) for r in await service.list_runs(project_id, transformation_id, limit)
    ]
