from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.deps import ProjectServiceDep
from control_plane.projects.schemas import ProjectCreate, ProjectRead, ProjectUpdate

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
async def list_projects(service: ProjectServiceDep) -> list[ProjectRead]:
    return [ProjectRead.model_validate(p) for p in await service.list()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_project(data: ProjectCreate, service: ProjectServiceDep) -> ProjectRead:
    # 201 even when provisioning failed: the project exists, with status "failed".
    return ProjectRead.model_validate(await service.create(data))


@router.get("/{project_id}")
async def get_project(project_id: str, service: ProjectServiceDep) -> ProjectRead:
    return ProjectRead.model_validate(await service.get(project_id))


@router.patch("/{project_id}")
async def update_project(
    project_id: str, data: ProjectUpdate, service: ProjectServiceDep
) -> ProjectRead:
    return ProjectRead.model_validate(await service.rename(project_id, data))


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    project_id: str,
    confirm_name: Annotated[
        str, Query(description="Must equal the display name, as a safety check")
    ],
    service: ProjectServiceDep,
) -> None:
    await service.delete(project_id, confirm_name)


@router.post("/{project_id}/retry")
async def retry_project(project_id: str, service: ProjectServiceDep) -> ProjectRead:
    return ProjectRead.model_validate(await service.retry(project_id))
