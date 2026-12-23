"""Volumes and their files, as the caller may see and change them.

Access follows the catalog: every member of the project reads and writes its catalogs'
volumes; only owners create, rename and delete volumes. An upload belongs to whoever
started it: no one else sees it, sends its parts or completes it.
"""

import re
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.catalogs.service import find_catalog
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.ingestions.models import Ingestion
from control_plane.ports import (
    CatalogServer,
    VolumeDownload,
    VolumeEntry,
    VolumeListing,
    VolumeObjectNotFoundError,
    VolumePart,
    VolumeStorage,
)
from control_plane.volumes.models import Volume, VolumeUpload
from control_plane.volumes.paths import check_file, check_folder
from control_plane.volumes.schemas import UploadCreate, VolumeCreate, VolumeUpdate
from control_plane.volumes.uploads import UPLOAD_LIFETIME, UploadLimits, part_count, part_length

# Entries per page of a folder listing.
MAX_LIMIT = 1000
# The one byte range a download passes on; others (several ranges, other units) are
# ignored, and the whole file is sent, as HTTP allows.
SINGLE_RANGE = re.compile(r"bytes=(\d+-\d*|-\d+)")
# Missing parts named in an error, at most.
SHOWN_PARTS = 10


class VolumeService:
    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        applier: AccessApplier,
        storage: VolumeStorage,
        limits: UploadLimits,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.applier = applier
        self.storage = storage
        self.limits = limits
        self.principal = principal

    async def list(
        self, project_id: str, catalog_name: str, namespace: str | None = None
    ) -> tuple[Catalog, Sequence[Volume]]:
        catalog = await find_catalog(self.session, self.principal, project_id, catalog_name)
        query = select(Volume).where(Volume.catalog_id == catalog.id)
        if namespace is not None:
            query = query.where(Volume.namespace == namespace)
        volumes = await self.session.scalars(query.order_by(Volume.namespace, Volume.name))
        return catalog, volumes.all()

    async def get(
        self,
        project_id: str,
        catalog_name: str,
        namespace: str,
        name: str,
        *,
        owner: bool = False,
    ) -> tuple[Catalog, Volume]:
        catalog = await find_catalog(
            self.session, self.principal, project_id, catalog_name, owner=owner
        )
        volume = await self.session.scalar(
            select(Volume).where(
                Volume.catalog_id == catalog.id,
                Volume.namespace == namespace,
                Volume.name == name,
            )
        )
        if volume is None:
            raise NotFoundError(f"Volume '{catalog_name}.{namespace}.{name}' not found")
        return catalog, volume

    async def create(
        self, project_id: str, catalog_name: str, data: VolumeCreate
    ) -> tuple[Catalog, Volume]:
        catalog = await find_catalog(
            self.session, self.principal, project_id, catalog_name, owner=True
        )
        _require_active(catalog)
        await self.catalog_server.create_namespace(catalog.id, (data.namespace,))
        await self.applier.commit_namespace(catalog, (data.namespace,))
        volume = Volume(
            id=uuid.uuid7(), catalog_id=catalog.id, namespace=data.namespace, name=data.name
        )
        self.session.add(volume)
        await self._commit(catalog_name, data.namespace, data.name)
        return catalog, volume

    async def rename(
        self, project_id: str, catalog_name: str, namespace: str, name: str, data: VolumeUpdate
    ) -> tuple[Catalog, Volume]:
        catalog, volume = await self.get(project_id, catalog_name, namespace, name, owner=True)
        volume.name = data.name
        await self._commit(catalog_name, namespace, data.name)
        return catalog, volume

    async def delete(
        self, project_id: str, catalog_name: str, namespace: str, name: str, confirm_name: str
    ) -> None:
        """Deletes the volume and every file in it."""
        if confirm_name != name:
            raise InvalidRequestError("confirm_name must match the volume name")
        catalog, volume = await self.get(project_id, catalog_name, namespace, name, owner=True)
        filler = await self.session.scalar(
            select(Ingestion.display_name).where(Ingestion.volume_id == volume.id).limit(1)
        )
        if filler is not None:
            raise ConflictError(
                f"Ingestion '{filler}' copies into volume '{name}': change or delete it first"
            )
        reader = await self.session.scalar(
            select(Ingestion.display_name).where(Ingestion.source_volume_id == volume.id).limit(1)
        )
        if reader is not None:
            raise ConflictError(
                f"Ingestion '{reader}' reads volume '{name}': change or delete it first"
            )
        # Files first: if that fails, the volume stays, and deleting it again finishes.
        uploads = await self.session.scalars(
            select(VolumeUpload).where(VolumeUpload.volume_id == volume.id)
        )
        for upload in uploads.all():
            await self.storage.abort_upload(
                catalog.bucket, volume.id, upload.path, upload.storage_upload_id
            )
        await self.storage.delete_folder(catalog.bucket, volume.id, "")
        await self.session.delete(volume)
        await self.session.commit()

    async def list_folder(
        self,
        project_id: str,
        catalog_name: str,
        namespace: str,
        name: str,
        folder: str,
        cursor: str | None,
        limit: int,
    ) -> tuple[Catalog, Volume, VolumeListing]:
        checked = check_folder(folder)
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        listing = await self.storage.list(
            catalog.bucket, volume.id, checked, cursor, min(max(limit, 1), MAX_LIMIT)
        )
        return catalog, volume, listing

    async def head(
        self, project_id: str, catalog_name: str, namespace: str, name: str, path: str
    ) -> tuple[Catalog, Volume, VolumeEntry]:
        checked = check_file(path)
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        return catalog, volume, await self.storage.head(catalog.bucket, volume.id, checked)

    async def delete_file(
        self, project_id: str, catalog_name: str, namespace: str, name: str, path: str
    ) -> None:
        checked = check_file(path)
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        await self.storage.delete_file(catalog.bucket, volume.id, checked)

    async def delete_folder(
        self, project_id: str, catalog_name: str, namespace: str, name: str, folder: str
    ) -> int:
        """Deletes every file under the folder. The volume itself is the owners' to empty."""
        checked = check_folder(folder)
        if checked == "":
            raise ConflictError("Delete the volume to delete all of its files")
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        deleted = await self.storage.delete_folder(catalog.bucket, volume.id, checked)
        if deleted == 0:
            raise VolumeObjectNotFoundError(f"No folder at '{checked}'")
        return deleted

    async def download(
        self,
        project_id: str,
        catalog_name: str,
        namespace: str,
        name: str,
        path: str,
        byte_range: str | None,
    ) -> VolumeDownload:
        checked = check_file(path)
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        bucket = catalog.bucket
        # The bytes may take long: no database connection is held meanwhile.
        await self.session.commit()
        if byte_range is not None and not SINGLE_RANGE.fullmatch(byte_range):
            byte_range = None
        return await self.storage.download(bucket, volume.id, checked, byte_range)

    async def start_upload(
        self, project_id: str, catalog_name: str, namespace: str, name: str, data: UploadCreate
    ) -> tuple[Catalog, Volume, VolumeUpload]:
        """Start uploading a file, which replaces the one at its path once completed."""
        checked = check_file(data.path)
        if data.size > self.limits.max_file_size:
            raise InvalidRequestError(f"Files may be at most {self.limits.max_file_size} bytes")
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        now = datetime.now(UTC)
        open_uploads = await self.session.scalar(
            select(func.count())
            .select_from(VolumeUpload)
            .where(self._mine(), VolumeUpload.expires_at > now)
        )
        if (open_uploads or 0) >= self.limits.max_uploads:
            raise ConflictError(
                f"You have {open_uploads} uploads open: complete or abort one first"
            )
        storage_upload_id = await self.storage.start_upload(catalog.bucket, volume.id, checked)
        upload = VolumeUpload(
            id=uuid.uuid7(),
            volume_id=volume.id,
            path=checked,
            created_by=self.principal.user_id,
            storage_upload_id=storage_upload_id,
            size=data.size,
            part_size=self.limits.part_size,
            expires_at=now + UPLOAD_LIFETIME,
        )
        self.session.add(upload)
        try:
            await self.session.commit()
        except Exception:
            await self.storage.abort_upload(catalog.bucket, volume.id, checked, storage_upload_id)
            raise
        return catalog, volume, upload

    async def get_upload(
        self, project_id: str, catalog_name: str, namespace: str, name: str, upload_id: uuid.UUID
    ) -> tuple[Catalog, Volume, VolumeUpload, Sequence[VolumePart]]:
        """The upload and the parts it has received, to resume it."""
        catalog, volume, upload = await self._upload(
            project_id, catalog_name, namespace, name, upload_id
        )
        parts = await self.storage.list_parts(
            catalog.bucket, volume.id, upload.path, upload.storage_upload_id
        )
        return catalog, volume, upload, parts

    async def send_part(
        self,
        project_id: str,
        catalog_name: str,
        namespace: str,
        name: str,
        upload_id: uuid.UUID,
        number: int,
        length: int,
        body: AsyncIterator[bytes],
    ) -> None:
        """Stream part `number` (from 1) to the object storage, replacing one sent before."""
        catalog, volume, upload = await self._upload(
            project_id, catalog_name, namespace, name, upload_id
        )
        parts = part_count(upload.size, upload.part_size)
        if number > parts:
            raise InvalidRequestError(f"The upload has {parts} parts")
        expected = part_length(upload.size, upload.part_size, number)
        if length != expected:
            raise InvalidRequestError(f"Part {number} must be {expected} bytes")
        bucket = catalog.bucket
        # The bytes may take long: no database connection is held meanwhile.
        await self.session.commit()
        await self.storage.send_part(
            bucket, volume.id, upload.path, upload.storage_upload_id, number, length, body
        )

    async def complete_upload(
        self, project_id: str, catalog_name: str, namespace: str, name: str, upload_id: uuid.UUID
    ) -> tuple[Catalog, Volume, VolumeEntry]:
        """Join the parts into the file, once every one of them has arrived."""
        catalog, volume, upload, received = await self.get_upload(
            project_id, catalog_name, namespace, name, upload_id
        )
        sizes = {part.number: part.size for part in received}
        missing = [
            str(number)
            for number in range(1, part_count(upload.size, upload.part_size) + 1)
            if sizes.get(number) != part_length(upload.size, upload.part_size, number)
        ]
        if missing:
            shown = ", ".join(missing[:SHOWN_PARTS]) + ("…" if len(missing) > SHOWN_PARTS else "")
            raise InvalidRequestError(f"Parts still to send: {shown}")
        entry = await self.storage.complete_upload(
            catalog.bucket, volume.id, upload.path, upload.storage_upload_id
        )
        await self.session.delete(upload)
        await self.session.commit()
        return catalog, volume, entry

    async def abort_upload(
        self, project_id: str, catalog_name: str, namespace: str, name: str, upload_id: uuid.UUID
    ) -> None:
        catalog, volume, upload = await self._upload(
            project_id, catalog_name, namespace, name, upload_id
        )
        await self.storage.abort_upload(
            catalog.bucket, volume.id, upload.path, upload.storage_upload_id
        )
        await self.session.delete(upload)
        await self.session.commit()

    async def _upload(
        self, project_id: str, catalog_name: str, namespace: str, name: str, upload_id: uuid.UUID
    ) -> tuple[Catalog, Volume, VolumeUpload]:
        catalog, volume = await self._readable(project_id, catalog_name, namespace, name)
        upload = await self.session.scalar(
            select(VolumeUpload).where(
                VolumeUpload.id == upload_id,
                VolumeUpload.volume_id == volume.id,
                self._mine(),
                VolumeUpload.expires_at > datetime.now(UTC),
            )
        )
        # Another caller's upload does not exist, as far as this caller knows.
        if upload is None:
            raise NotFoundError("Upload not found")
        return catalog, volume, upload

    def _mine(self) -> ColumnElement[bool]:
        return VolumeUpload.created_by.is_not_distinct_from(self.principal.user_id)

    async def _readable(
        self, project_id: str, catalog_name: str, namespace: str, name: str
    ) -> tuple[Catalog, Volume]:
        catalog, volume = await self.get(project_id, catalog_name, namespace, name)
        _require_active(catalog)
        return catalog, volume

    async def _commit(self, catalog_name: str, namespace: str, name: str) -> None:
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Volume '{catalog_name}.{namespace}.{name}' already exists"
            ) from None


def _require_active(catalog: Catalog) -> None:
    if catalog.status != CatalogStatus.ACTIVE:
        raise ConflictError(f"Catalog '{catalog.sql_name}' is not active")
