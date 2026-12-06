from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.catalogs.schemas import CatalogCreate, CatalogRead, CatalogUpdate
from control_plane.deps import CatalogServiceDep

router = APIRouter(prefix="/projects/{project_slug}/catalogs", tags=["catalogs"])


@router.get("")
async def list_catalogs(project_slug: str, service: CatalogServiceDep) -> list[CatalogRead]:
    return [CatalogRead.model_validate(c) for c in await service.list(project_slug)]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_catalog(
    project_slug: str, data: CatalogCreate, service: CatalogServiceDep
) -> CatalogRead:
    # 201 even when provisioning failed: the catalog exists, with status "failed".
    return CatalogRead.model_validate(await service.create(project_slug, data))


@router.get("/{slug}")
async def get_catalog(project_slug: str, slug: str, service: CatalogServiceDep) -> CatalogRead:
    return CatalogRead.model_validate(await service.get(project_slug, slug))


@router.patch("/{slug}")
async def update_catalog(
    project_slug: str, slug: str, data: CatalogUpdate, service: CatalogServiceDep
) -> CatalogRead:
    return CatalogRead.model_validate(await service.rename(project_slug, slug, data))


@router.delete("/{slug}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_catalog(
    project_slug: str,
    slug: str,
    confirm_slug: Annotated[str, Query(description="Must equal the slug, as a safety check")],
    service: CatalogServiceDep,
) -> None:
    await service.delete(project_slug, slug, confirm_slug)


@router.post("/{slug}/retry")
async def retry_catalog(project_slug: str, slug: str, service: CatalogServiceDep) -> CatalogRead:
    return CatalogRead.model_validate(await service.retry(project_slug, slug))
