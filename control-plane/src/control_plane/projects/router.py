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


@router.get("/{slug}")
async def get_project(slug: str, service: ProjectServiceDep) -> ProjectRead:
    return ProjectRead.model_validate(await service.get(slug))


@router.patch("/{slug}")
async def update_project(slug: str, data: ProjectUpdate, service: ProjectServiceDep) -> ProjectRead:
    return ProjectRead.model_validate(await service.rename(slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_project(
    slug: str,
    confirm_slug: Annotated[str, Query(description="Must equal the slug, as a safety check")],
    service: ProjectServiceDep,
) -> None:
    await service.delete(slug, confirm_slug)


@router.post("/{slug}/retry")
async def retry_project(slug: str, service: ProjectServiceDep) -> ProjectRead:
    return ProjectRead.model_validate(await service.retry(slug))
