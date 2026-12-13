from typing import Annotated

from fastapi import APIRouter, Query, status

from control_plane.catalogs.models import Catalog
from control_plane.deps import VolumeServiceDep
from control_plane.ports import VolumeEntry
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import logical_path
from control_plane.volumes.schemas import (
    EntryRead,
    FolderDeleted,
    FolderListing,
    VolumeCreate,
    VolumeRead,
    VolumeUpdate,
)

router = APIRouter(
    prefix="/projects/{project_slug}/catalogs/{catalog_slug}/volumes", tags=["volumes"]
)
VOLUME = "/{namespace}/{name}"

# Paths go in the query, relative to the volume, so they need no escaping in the URL path.
FilePath = Annotated[str, Query(description="The file's path in the volume, such as a/b.csv")]
FolderPath = Annotated[
    str, Query(description="The folder's path in the volume, such as a/b; empty for the volume")
]


@router.get("")
async def list_volumes(
    project_slug: str,
    catalog_slug: str,
    service: VolumeServiceDep,
    namespace: Annotated[str | None, Query(description="Only the volumes of this one")] = None,
) -> list[VolumeRead]:
    catalog, volumes = await service.list(project_slug, catalog_slug, namespace)
    return [_volume(catalog, volume) for volume in volumes]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_volume(
    project_slug: str, catalog_slug: str, data: VolumeCreate, service: VolumeServiceDep
) -> VolumeRead:
    return _volume(*await service.create(project_slug, catalog_slug, data))


@router.get(VOLUME)
async def get_volume(
    project_slug: str, catalog_slug: str, namespace: str, name: str, service: VolumeServiceDep
) -> VolumeRead:
    return _volume(*await service.get(project_slug, catalog_slug, namespace, name))


@router.patch(VOLUME)
async def rename_volume(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    data: VolumeUpdate,
    service: VolumeServiceDep,
) -> VolumeRead:
    return _volume(*await service.rename(project_slug, catalog_slug, namespace, name, data))


@router.delete(VOLUME, status_code=status.HTTP_204_NO_CONTENT)
async def delete_volume(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    confirm_name: Annotated[str, Query(description="Must equal the name, as a safety check")],
    service: VolumeServiceDep,
) -> None:
    """Deletes the volume and every file in it."""
    await service.delete(project_slug, catalog_slug, namespace, name, confirm_name)


@router.get(VOLUME + "/folders")
async def list_folder(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    service: VolumeServiceDep,
    path: FolderPath = "",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> FolderListing:
    """One level of the folder: the folders and files directly in it."""
    catalog, volume, listing = await service.list_folder(
        project_slug, catalog_slug, namespace, name, path, cursor, limit
    )
    return FolderListing(
        entries=[_entry(catalog, volume, entry) for entry in listing.entries],
        cursor=listing.cursor,
    )


@router.delete(VOLUME + "/folders")
async def delete_folder(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    path: FolderPath,
    service: VolumeServiceDep,
) -> FolderDeleted:
    """Deletes every file under the folder, in its subfolders too."""
    deleted = await service.delete_folder(project_slug, catalog_slug, namespace, name, path)
    return FolderDeleted(deleted_files=deleted)


@router.get(VOLUME + "/files")
async def get_file(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    path: FilePath,
    service: VolumeServiceDep,
) -> EntryRead:
    """The file's details, not its content."""
    return _entry(*await service.head(project_slug, catalog_slug, namespace, name, path))


@router.delete(VOLUME + "/files", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    project_slug: str,
    catalog_slug: str,
    namespace: str,
    name: str,
    path: FilePath,
    service: VolumeServiceDep,
) -> None:
    await service.delete_file(project_slug, catalog_slug, namespace, name, path)


def _volume(catalog: Catalog, volume: Volume) -> VolumeRead:
    return VolumeRead(
        id=volume.id,
        catalog=catalog.slug,
        namespace=volume.namespace,
        name=volume.name,
        path=logical_path(catalog.slug, volume.namespace, volume.name, ""),
        created_at=volume.created_at,
        updated_at=volume.updated_at,
    )


def _entry(catalog: Catalog, volume: Volume, entry: VolumeEntry) -> EntryRead:
    last = entry.path.removesuffix("/").rsplit("/", 1)[-1]
    return EntryRead(
        name=last + "/" if entry.folder else last,
        path=logical_path(catalog.slug, volume.namespace, volume.name, entry.path),
        folder=entry.folder,
        size=entry.size,
        modified_at=entry.modified_at,
        etag=entry.etag,
    )
