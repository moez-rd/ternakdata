from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import JobServiceDep
from control_plane.jobs.schemas import JobCreate, JobRead, JobUpdate
from control_plane.runs.schemas import RunRead

router = APIRouter(prefix="/projects/{project_id}/jobs", tags=["jobs"])


@router.get("")
async def list_jobs(project_id: str, service: JobServiceDep) -> list[JobRead]:
    return [JobRead.of(j) for j in await service.list(project_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_job(project_id: str, data: JobCreate, service: JobServiceDep) -> JobRead:
    return JobRead.of(await service.create(project_id, data))


@router.get("/{job_id}")
async def get_job(project_id: str, job_id: str, service: JobServiceDep) -> JobRead:
    return JobRead.of(await service.get(project_id, job_id))


@router.patch("/{job_id}")
async def update_job(
    project_id: str, job_id: str, data: JobUpdate, service: JobServiceDep
) -> JobRead:
    return JobRead.of(await service.update(project_id, job_id, data))


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(project_id: str, job_id: str, service: JobServiceDep) -> None:
    """Deletes the job. Its runs stay in its target's history; those still waiting are
    cancelled."""
    await service.delete(project_id, job_id)


@router.post("/{job_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_job_run(project_id: str, job_id: str, service: JobServiceDep) -> RunRead:
    """Queues a run of the job's target with the job's parameters. A failed run is tried
    again as the job says. Follow it on its target's runs."""
    run = await service.start_run(project_id, job_id)
    return RunRead.of(run, await service.usable_accounts(project_id))


@router.get("/{job_id}/runs")
async def list_job_runs(
    project_id: str,
    job_id: str,
    service: JobServiceDep,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[RunRead]:
    """The job's runs, the latest first: those its triggers started, its retries, and
    those started with POST .../runs."""
    usable = await service.usable_accounts(project_id)
    return [RunRead.of(r, usable) for r in await service.list_runs(project_id, job_id, limit)]
