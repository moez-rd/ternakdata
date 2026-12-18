from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.catalogs.schemas import (
    CatalogCreate,
    CatalogRead,
    CatalogUpdate,
    NamespaceCreate,
    TableDescription,
)
from control_plane.deps import CatalogServiceDep

router = APIRouter(prefix="/projects/{project_slug}/catalogs", tags=["catalogs"])

# A namespace is a path of levels, repeated in the query: ?namespace=sales&namespace=bronze
# for sales.bronze. No level then needs escaping, whatever it holds.
NamespaceQuery = Annotated[
    list[str],
    Query(min_length=1, description="The namespace's levels, outermost first"),
]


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
    return CatalogRead.model_validate(await service.update(project_slug, slug, data))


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


@router.get("/{slug}/namespaces")
async def list_namespaces(
    project_slug: str,
    slug: str,
    service: CatalogServiceDep,
    parent: Annotated[
        list[str] | None,
        Query(description="List the namespaces inside this one, by its levels; omit for the top"),
    ] = None,
) -> list[list[str]]:
    namespaces = await service.list_namespaces(project_slug, slug, tuple(parent or ()))
    return [list(namespace) for namespace in namespaces]


@router.post("/{slug}/namespaces", status_code=status.HTTP_201_CREATED)
async def create_namespace(
    project_slug: str, slug: str, data: NamespaceCreate, service: CatalogServiceDep
) -> list[str]:
    await service.create_namespace(project_slug, slug, tuple(data.namespace))
    return data.namespace


@router.delete("/{slug}/namespaces", status_code=status.HTTP_204_NO_CONTENT)
async def delete_namespace(
    project_slug: str, slug: str, namespace: NamespaceQuery, service: CatalogServiceDep
) -> None:
    """Refused (409) while it holds tables, namespaces or volumes."""
    await service.delete_namespace(project_slug, slug, tuple(namespace))


@router.get("/{slug}/tables")
async def list_tables(
    project_slug: str, slug: str, namespace: NamespaceQuery, service: CatalogServiceDep
) -> list[str]:
    """The tables directly in the namespace, not in the namespaces inside it."""
    return list(await service.list_tables(project_slug, slug, tuple(namespace)))


@router.get("/{slug}/tables/{table}")
async def describe_table(
    project_slug: str,
    slug: str,
    table: str,
    namespace: NamespaceQuery,
    service: CatalogServiceDep,
) -> TableDescription:
    found = await service.describe_table(project_slug, slug, tuple(namespace), table)
    return TableDescription.of(slug, found)
