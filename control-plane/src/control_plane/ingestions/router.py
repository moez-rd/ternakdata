from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import IngestionServiceDep
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.schemas import IngestionCreate, IngestionRead, IngestionUpdate
from control_plane.ingestions.service import IngestionService
from control_plane.runs.schemas import IngestionRunRequest, RunRead
from control_plane.versions.schemas import (
    VersionChangesRead,
    VersionDetail,
    VersionRead,
    version_detail,
)

router = APIRouter(prefix="/projects/{project_id}/ingestions", tags=["ingestions"])


async def _read(service: IngestionService, project_id: str, ingestion: Ingestion) -> IngestionRead:
    missing = await service.missing_grants([ingestion])
    return IngestionRead.of(
        ingestion, await service.usable_accounts(project_id), missing[ingestion.id]
    )


@router.get("")
async def list_ingestions(project_id: str, service: IngestionServiceDep) -> list[IngestionRead]:
    usable = await service.usable_accounts(project_id)
    ingestions = await service.list(project_id)
    missing = await service.missing_grants(ingestions)
    return [IngestionRead.of(p, usable, missing[p.id]) for p in ingestions]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_ingestion(
    project_id: str, data: IngestionCreate, service: IngestionServiceDep
) -> IngestionRead:
    return await _read(service, project_id, await service.create(project_id, data))


@router.get("/{ingestion_id}")
async def get_ingestion(
    project_id: str, ingestion_id: str, service: IngestionServiceDep
) -> IngestionRead:
    return await _read(service, project_id, await service.get(project_id, ingestion_id))


@router.patch("/{ingestion_id}")
async def update_ingestion(
    project_id: str, ingestion_id: str, data: IngestionUpdate, service: IngestionServiceDep
) -> IngestionRead:
    return await _read(service, project_id, await service.update(project_id, ingestion_id, data))


@router.delete("/{ingestion_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_ingestion(
    project_id: str, ingestion_id: str, service: IngestionServiceDep
) -> None:
    """Deletes the ingestion and its runs. The tables it wrote stay."""
    await service.delete(project_id, ingestion_id)


@router.post("/{ingestion_id}/versions", status_code=status.HTTP_201_CREATED)
async def publish_ingestion(
    project_id: str, ingestion_id: str, service: IngestionServiceDep
) -> VersionRead:
    """Publishes a Python ingestion's workspace folder as the next version, for owners: runs
    run it from then on, once its environment is built. 400 when its requirements.txt cannot
    be resolved with wheels, 409 when nothing changed since the latest version."""
    return VersionRead.model_validate(await service.publish(project_id, ingestion_id))


@router.get("/{ingestion_id}/versions")
async def list_ingestion_versions(
    project_id: str, ingestion_id: str, service: IngestionServiceDep
) -> list[VersionRead]:
    """The latest first."""
    return [
        VersionRead.model_validate(version)
        for version in await service.list_versions(project_id, ingestion_id)
    ]


@router.get("/{ingestion_id}/versions/{number}")
async def get_ingestion_version(
    project_id: str, ingestion_id: str, number: int, service: IngestionServiceDep
) -> VersionDetail:
    return version_detail(*await service.get_version(project_id, ingestion_id, number))


@router.get("/{ingestion_id}/changes")
async def get_ingestion_changes(
    project_id: str, ingestion_id: str, service: IngestionServiceDep
) -> VersionChangesRead:
    """What publishing now would change: the paths added, changed and removed since the
    latest version."""
    return VersionChangesRead.model_validate(await service.changes(project_id, ingestion_id))


@router.post("/{ingestion_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    project_id: str,
    ingestion_id: str,
    service: IngestionServiceDep,
    data: IngestionRunRequest | None = None,
) -> RunRead:
    """Queues a run, of all the ingestion's tables unless the body names some. A body that asks
    for anything but the default needs use permission on the run-as account. The orchestrator
    starts it; follow it with GET /projects/{project_id}/runs/{run_id}."""
    parameters = data.model_dump(exclude_none=True) if data is not None else {}
    run = await service.start_run(project_id, ingestion_id, parameters)
    return RunRead.of(run, await service.usable_accounts(project_id))


@router.get("/{ingestion_id}/runs")
async def list_runs(
    project_id: str,
    ingestion_id: str,
    service: IngestionServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The latest runs first."""
    usable = await service.usable_accounts(project_id)
    return [RunRead.of(r, usable) for r in await service.list_runs(project_id, ingestion_id, limit)]
