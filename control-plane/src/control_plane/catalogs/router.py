from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.catalogs.models import Catalog
from control_plane.catalogs.schemas import (
    CatalogCreate,
    CatalogRead,
    CatalogUpdate,
    NamespaceCreate,
    TableDescription,
)
from control_plane.catalogs.service import CatalogService
from control_plane.deps import CatalogServiceDep

router = APIRouter(prefix="/projects/{project_id}/catalogs", tags=["catalogs"])

# A namespace is a path of levels, repeated in the query: ?namespace=sales&namespace=bronze
# for sales.bronze. No level then needs escaping, whatever it holds.
NamespaceQuery = Annotated[
    list[str],
    Query(min_length=1, description="The namespace's levels, outermost first"),
]


async def _read(service: CatalogService, catalog: Catalog) -> CatalogRead:
    return CatalogRead.of(catalog, (await service.writable([catalog]))[catalog.id])


@router.get("")
async def list_catalogs(project_id: str, service: CatalogServiceDep) -> list[CatalogRead]:
    """The catalogs that the caller may read, or may read something in. Any other is not found,
    here and below, as are namespaces and tables."""
    catalogs = await service.list(project_id)
    writable = await service.writable(catalogs)
    return [CatalogRead.of(catalog, writable[catalog.id]) for catalog in catalogs]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_catalog(
    project_id: str, data: CatalogCreate, service: CatalogServiceDep
) -> CatalogRead:
    # 201 even when provisioning failed: the catalog exists, with status "failed".
    return await _read(service, await service.create(project_id, data))


@router.get("/{catalog_name}")
async def get_catalog(
    project_id: str, catalog_name: str, service: CatalogServiceDep
) -> CatalogRead:
    return await _read(service, await service.get(project_id, catalog_name))


@router.patch("/{catalog_name}")
async def update_catalog(
    project_id: str, catalog_name: str, data: CatalogUpdate, service: CatalogServiceDep
) -> CatalogRead:
    return await _read(service, await service.update(project_id, catalog_name, data))


@router.delete("/{catalog_name}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_catalog(
    project_id: str,
    catalog_name: str,
    confirm_sql_name: Annotated[
        str, Query(description="Must equal the name in SQL, as a safety check")
    ],
    service: CatalogServiceDep,
) -> None:
    await service.delete(project_id, catalog_name, confirm_sql_name)


@router.post("/{catalog_name}/retry")
async def retry_catalog(
    project_id: str, catalog_name: str, service: CatalogServiceDep
) -> CatalogRead:
    return await _read(service, await service.retry(project_id, catalog_name))


@router.get("/{catalog_name}/namespaces")
async def list_namespaces(
    project_id: str,
    catalog_name: str,
    service: CatalogServiceDep,
    parent: Annotated[
        list[str] | None,
        Query(description="List the namespaces inside this one, by its levels; omit for the top"),
    ] = None,
) -> list[list[str]]:
    """The namespaces that the caller may read, or may read something in."""
    namespaces = await service.list_namespaces(project_id, catalog_name, tuple(parent or ()))
    return [list(namespace) for namespace in namespaces]


@router.post("/{catalog_name}/namespaces", status_code=status.HTTP_201_CREATED)
async def create_namespace(
    project_id: str, catalog_name: str, data: NamespaceCreate, service: CatalogServiceDep
) -> list[str]:
    await service.create_namespace(project_id, catalog_name, tuple(data.namespace))
    return data.namespace


@router.delete("/{catalog_name}/namespaces", status_code=status.HTTP_204_NO_CONTENT)
async def delete_namespace(
    project_id: str, catalog_name: str, namespace: NamespaceQuery, service: CatalogServiceDep
) -> None:
    """Refused (409) while it holds tables, namespaces or volumes. The grants on it go with it,
    and those on what was in it."""
    await service.delete_namespace(project_id, catalog_name, tuple(namespace))


@router.get("/{catalog_name}/tables")
async def list_tables(
    project_id: str, catalog_name: str, namespace: NamespaceQuery, service: CatalogServiceDep
) -> list[str]:
    """The tables directly in the namespace, not in the namespaces inside it, that the caller
    may read."""
    return list(await service.list_tables(project_id, catalog_name, tuple(namespace)))


@router.get("/{catalog_name}/tables/{table}")
async def describe_table(
    project_id: str,
    catalog_name: str,
    table: str,
    namespace: NamespaceQuery,
    service: CatalogServiceDep,
) -> TableDescription:
    found = await service.describe_table(project_id, catalog_name, tuple(namespace), table)
    return TableDescription.of(catalog_name, found)
