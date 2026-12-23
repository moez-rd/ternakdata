from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import JobServiceDep
from control_plane.jobs.schemas import JobCreate, JobRead, JobRunRequest, JobUpdate
from control_plane.runs.schemas import RunRead
from control_plane.versions.schemas import (
    VersionChangesRead,
    VersionDetail,
    VersionRead,
    version_detail,
)

router = APIRouter(prefix="/projects/{project_id}/jobs", tags=["jobs"])


@router.get("")
async def list_jobs(project_id: str, service: JobServiceDep) -> list[JobRead]:
    usable = await service.usable_accounts(project_id)
    return [JobRead.of(j, usable) for j in await service.list(project_id)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_job(project_id: str, data: JobCreate, service: JobServiceDep) -> JobRead:
    job = await service.create(project_id, data)
    return JobRead.of(job, await service.usable_accounts(project_id))


@router.get("/{job_id}")
async def get_job(project_id: str, job_id: str, service: JobServiceDep) -> JobRead:
    job = await service.get(project_id, job_id)
    return JobRead.of(job, await service.usable_accounts(project_id))


@router.patch("/{job_id}")
async def update_job(
    project_id: str, job_id: str, data: JobUpdate, service: JobServiceDep
) -> JobRead:
    job = await service.update(project_id, job_id, data)
    return JobRead.of(job, await service.usable_accounts(project_id))


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_job(project_id: str, job_id: str, service: JobServiceDep) -> None:
    """Deletes the job and cancels its runs that still wait. The others stay in its target's
    history. A script goes with its job, and with it all its runs, their logs and outputs, and
    its versions: 409 while a run is going, or while another job runs after it."""
    await service.delete(project_id, job_id)


@router.post("/{job_id}/versions", status_code=status.HTTP_201_CREATED)
async def publish_job(project_id: str, job_id: str, service: JobServiceDep) -> VersionRead:
    """Publishes the folder of the job's script as the next version: runs run it from then on,
    once its environment is built. Needs use permission on the run-as account. 400 for a job
    without a script or with one from Git, and when its requirements.txt cannot be resolved with
    wheels; 409 when nothing changed since the latest version."""
    return VersionRead.model_validate(await service.publish(project_id, job_id))


@router.get("/{job_id}/versions")
async def list_job_versions(
    project_id: str, job_id: str, service: JobServiceDep
) -> list[VersionRead]:
    """The versions of the job's script, the latest first. 400 for a script from Git."""
    return [
        VersionRead.model_validate(version)
        for version in await service.list_versions(project_id, job_id)
    ]


@router.get("/{job_id}/versions/{number}")
async def get_job_version(
    project_id: str, job_id: str, number: int, service: JobServiceDep
) -> VersionDetail:
    return version_detail(*await service.get_version(project_id, job_id, number))


@router.get("/{job_id}/changes")
async def get_job_changes(
    project_id: str, job_id: str, service: JobServiceDep
) -> VersionChangesRead:
    """What publishing the job's script now would change: the paths added, changed and removed
    since the latest version. 400 for a script from Git."""
    return VersionChangesRead.model_validate(await service.changes(project_id, job_id))


@router.post("/{job_id}/runs", status_code=status.HTTP_202_ACCEPTED)
async def start_job_run(
    project_id: str, job_id: str, service: JobServiceDep, data: JobRunRequest | None = None
) -> RunRead:
    """Queues a run of the job's target with the job's parameters. A failed run is tried
    again as the job says. Follow it on its target's runs."""
    run = await service.start_run(project_id, job_id, data.parameters if data else None)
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
