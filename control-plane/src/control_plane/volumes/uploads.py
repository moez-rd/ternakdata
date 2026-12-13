"""Uploads in parts: their limits, how a file splits into parts, and their cleanup."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import anyio
from sqlalchemy import select

from control_plane.catalogs.models import Catalog
from control_plane.db import OpenDb
from control_plane.ports import VolumeStorage
from control_plane.volumes.models import Volume, VolumeUpload

logger = logging.getLogger(__name__)

# How long an upload may stay open before the cleanup aborts it.
UPLOAD_LIFETIME = timedelta(hours=24)
# How often the cleanup looks for expired uploads.
CLEANUP_INTERVAL = timedelta(minutes=15)


@dataclass(frozen=True)
class UploadLimits:
    """From the settings VOLUME_MAX_FILE_SIZE, VOLUME_PART_SIZE and VOLUME_MAX_UPLOADS."""

    max_file_size: int
    part_size: int
    # Uploads one caller may have open at once.
    max_uploads: int


def part_count(size: int, part_size: int) -> int:
    """Parts a file of `size` bytes is sent in. An empty file is one empty part."""
    return max(1, -(-size // part_size))


def part_length(size: int, part_size: int, number: int) -> int:
    """Bytes in part `number` (from 1): `part_size`, but the last part holds the rest."""
    return min(part_size, size - (number - 1) * part_size)


async def abort_expired_uploads(open_db: OpenDb, storage: VolumeStorage) -> int:
    """Abort the uploads past their expiry, in the object storage too; return how many."""
    aborted = 0
    async with open_db() as session:
        rows = await session.execute(
            select(VolumeUpload, Catalog.bucket)
            .join(Volume, Volume.id == VolumeUpload.volume_id)
            .join(Catalog, Catalog.id == Volume.catalog_id)
            .where(VolumeUpload.expires_at <= datetime.now(UTC))
        )
        for upload, bucket in rows.all():
            await storage.abort_upload(
                bucket, upload.volume_id, upload.path, upload.storage_upload_id
            )
            await session.delete(upload)
            await session.commit()
            aborted += 1
    return aborted


async def keep_aborting_expired_uploads(open_db: OpenDb, storage: VolumeStorage) -> None:
    """Runs abort_expired_uploads every CLEANUP_INTERVAL, for as long as the control plane
    runs."""
    while True:
        try:
            if aborted := await abort_expired_uploads(open_db, storage):
                logger.info("aborted %d expired uploads to volumes", aborted)
        except Exception:
            logger.exception("could not abort the expired uploads to volumes")
        await anyio.sleep(CLEANUP_INTERVAL.total_seconds())
