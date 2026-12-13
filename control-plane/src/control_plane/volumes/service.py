"""Volumes and their files, as the caller may see and change them.

Access follows the catalog: every member of the project reads and writes its catalogs'
volumes; only owners create, rename and delete volumes.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.catalogs.service import CatalogService
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ports import (
    CatalogServer,
    ObjectStorage,
    VolumeEntry,
    VolumeListing,
    VolumeObjectNotFoundError,
    VolumeStorage,
)
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import check_file, check_folder
from control_plane.volumes.schemas import VolumeCreate, VolumeUpdate

# Entries per page of a folder listing.
MAX_LIMIT = 1000


class VolumeService:
    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        object_storage: ObjectStorage,
        storage: VolumeStorage,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.storage = storage
        self.catalogs = CatalogService(session, catalog_server, object_storage, principal)

    async def list(
        self, project_slug: str, catalog_slug: str, namespace: str | None = None
    ) -> tuple[Catalog, Sequence[Volume]]:
        catalog = await self.catalogs.get(project_slug, catalog_slug)
        query = select(Volume).where(Volume.catalog_id == catalog.id)
        if namespace is not None:
            query = query.where(Volume.namespace == namespace)
        volumes = await self.session.scalars(query.order_by(Volume.namespace, Volume.name))
        return catalog, volumes.all()

    async def get(
        self,
        project_slug: str,
        catalog_slug: str,
        namespace: str,
        name: str,
        *,
        owner: bool = False,
    ) -> tuple[Catalog, Volume]:
        catalog = await self.catalogs.get(project_slug, catalog_slug, owner=owner)
        volume = await self.session.scalar(
            select(Volume).where(
                Volume.catalog_id == catalog.id,
                Volume.namespace == namespace,
                Volume.name == name,
            )
        )
        if volume is None:
            raise NotFoundError(f"Volume '{catalog_slug}.{namespace}.{name}' not found")
        return catalog, volume

    async def create(
        self, project_slug: str, catalog_slug: str, data: VolumeCreate
    ) -> tuple[Catalog, Volume]:
        catalog = await self.catalogs.get(project_slug, catalog_slug, owner=True)
        _require_active(catalog)
        await self.catalog_server.create_namespace(catalog.id, (data.namespace,))
        volume = Volume(
            id=uuid.uuid7(), catalog_id=catalog.id, namespace=data.namespace, name=data.name
        )
        self.session.add(volume)
        await self._commit(catalog_slug, data.namespace, data.name)
        return catalog, volume

    async def rename(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str, data: VolumeUpdate
    ) -> tuple[Catalog, Volume]:
        catalog, volume = await self.get(project_slug, catalog_slug, namespace, name, owner=True)
        volume.name = data.name
        await self._commit(catalog_slug, namespace, data.name)
        return catalog, volume

    async def delete(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str, confirm_name: str
    ) -> None:
        """Deletes the volume and every file in it."""
        if confirm_name != name:
            raise InvalidRequestError("confirm_name must match the volume name")
        catalog, volume = await self.get(project_slug, catalog_slug, namespace, name, owner=True)
        # Files first: if that fails, the volume stays, and deleting it again finishes.
        await self.storage.delete_folder(catalog.bucket, volume.id, "")
        await self.session.delete(volume)
        await self.session.commit()

    async def list_folder(
        self,
        project_slug: str,
        catalog_slug: str,
        namespace: str,
        name: str,
        folder: str,
        cursor: str | None,
        limit: int,
    ) -> tuple[Catalog, Volume, VolumeListing]:
        checked = check_folder(folder)
        catalog, volume = await self._readable(project_slug, catalog_slug, namespace, name)
        listing = await self.storage.list(
            catalog.bucket, volume.id, checked, cursor, min(max(limit, 1), MAX_LIMIT)
        )
        return catalog, volume, listing

    async def head(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str, path: str
    ) -> tuple[Catalog, Volume, VolumeEntry]:
        checked = check_file(path)
        catalog, volume = await self._readable(project_slug, catalog_slug, namespace, name)
        return catalog, volume, await self.storage.head(catalog.bucket, volume.id, checked)

    async def delete_file(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str, path: str
    ) -> None:
        checked = check_file(path)
        catalog, volume = await self._readable(project_slug, catalog_slug, namespace, name)
        await self.storage.delete_file(catalog.bucket, volume.id, checked)

    async def delete_folder(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str, folder: str
    ) -> int:
        """Deletes every file under the folder. The volume itself is the owners' to empty."""
        checked = check_folder(folder)
        if checked == "":
            raise ConflictError("Delete the volume to delete all of its files")
        catalog, volume = await self._readable(project_slug, catalog_slug, namespace, name)
        deleted = await self.storage.delete_folder(catalog.bucket, volume.id, checked)
        if deleted == 0:
            raise VolumeObjectNotFoundError(f"No folder at '{checked}'")
        return deleted

    async def _readable(
        self, project_slug: str, catalog_slug: str, namespace: str, name: str
    ) -> tuple[Catalog, Volume]:
        catalog, volume = await self.get(project_slug, catalog_slug, namespace, name)
        _require_active(catalog)
        return catalog, volume

    async def _commit(self, catalog_slug: str, namespace: str, name: str) -> None:
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Volume '{catalog_slug}.{namespace}.{name}' already exists"
            ) from None


def _require_active(catalog: Catalog) -> None:
    if catalog.status != CatalogStatus.ACTIVE:
        raise ConflictError(f"Catalog '{catalog.slug}' is not active")
