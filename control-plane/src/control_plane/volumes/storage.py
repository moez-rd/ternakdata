"""VolumeStorage on RustFS: the only code that reaches RustFS for volumes.

Takes paths that volumes/paths.py has checked, builds keys only through it, and returns
entries with nothing specific to S3. A directory table later would be another
VolumeStorage, not changes across the callers.
"""

import uuid
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

from anyio import to_thread
from botocore.exceptions import BotoCoreError, ClientError

from control_plane.ports import (
    ObjectStorageError,
    VolumeEntry,
    VolumeListing,
    VolumeObjectNotFoundError,
)
from control_plane.volumes.paths import object_key

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef

# DeleteObjects accepts at most this many keys per request.
DELETE_BATCH = 1000
# Bytes per chunk of a file being read.
READ_CHUNK = 1024 * 1024
MISSING = ("404", "NoSuchKey", "NotFound")


class S3VolumeStorage:
    """The boto3 client blocks, so every call runs in a worker thread."""

    def __init__(self, client: S3Client) -> None:
        self._client = client

    async def list(
        self, bucket: str, volume_id: uuid.UUID, folder: str, cursor: str | None, limit: int
    ) -> VolumeListing:
        return await to_thread.run_sync(self._list, bucket, volume_id, folder, cursor, limit)

    async def head(self, bucket: str, volume_id: uuid.UUID, path: str) -> VolumeEntry:
        return await to_thread.run_sync(self._head, bucket, volume_id, path)

    async def read(self, bucket: str, volume_id: uuid.UUID, path: str) -> AsyncIterator[bytes]:
        body = await to_thread.run_sync(self._open, bucket, volume_id, path)
        try:
            while chunk := await to_thread.run_sync(body.read, READ_CHUNK):
                yield chunk
        finally:
            body.close()

    async def write(self, bucket: str, volume_id: uuid.UUID, path: str, data: bytes) -> VolumeEntry:
        return await to_thread.run_sync(self._write, bucket, volume_id, path, data)

    async def delete_file(self, bucket: str, volume_id: uuid.UUID, path: str) -> None:
        await to_thread.run_sync(self._delete_file, bucket, volume_id, path)

    async def delete_folder(self, bucket: str, volume_id: uuid.UUID, folder: str) -> int:
        return await to_thread.run_sync(self._delete_folder, bucket, volume_id, folder)

    def _list(
        self, bucket: str, volume_id: uuid.UUID, folder: str, cursor: str | None, limit: int
    ) -> VolumeListing:
        root = object_key(volume_id, "")
        prefix = object_key(volume_id, folder)
        options: dict[str, Any] = {"ContinuationToken": cursor} if cursor else {}
        with _errors():
            page = self._client.list_objects_v2(
                Bucket=bucket, Prefix=prefix, Delimiter="/", MaxKeys=limit, **options
            )
        entries = [
            VolumeEntry(path=common["Prefix"].removeprefix(root), folder=True)
            for common in page.get("CommonPrefixes", [])
        ]
        entries += [
            _entry(item["Key"].removeprefix(root), item["Size"], item["LastModified"], item["ETag"])
            for item in page.get("Contents", [])
            # A folder marker, as some tools write: the folder itself, not a file in it.
            if item["Key"] != prefix
        ]
        entries.sort(key=lambda entry: entry.path)
        token = page.get("NextContinuationToken") if page.get("IsTruncated") else None
        return VolumeListing(entries=entries, cursor=token)

    def _head(self, bucket: str, volume_id: uuid.UUID, path: str) -> VolumeEntry:
        with _errors(path):
            found = self._client.head_object(Bucket=bucket, Key=object_key(volume_id, path))
        return _entry(path, found["ContentLength"], found["LastModified"], found["ETag"])

    def _open(self, bucket: str, volume_id: uuid.UUID, path: str) -> Any:
        with _errors(path):
            return self._client.get_object(Bucket=bucket, Key=object_key(volume_id, path))["Body"]

    def _write(self, bucket: str, volume_id: uuid.UUID, path: str, data: bytes) -> VolumeEntry:
        with _errors():
            self._client.put_object(Bucket=bucket, Key=object_key(volume_id, path), Body=data)
        return self._head(bucket, volume_id, path)

    def _delete_file(self, bucket: str, volume_id: uuid.UUID, path: str) -> None:
        # S3 deletes a missing key without complaint; the caller should hear of it.
        self._head(bucket, volume_id, path)
        with _errors():
            self._client.delete_object(Bucket=bucket, Key=object_key(volume_id, path))

    def _delete_folder(self, bucket: str, volume_id: uuid.UUID, folder: str) -> int:
        deleted = 0
        batch: list[ObjectIdentifierTypeDef] = []
        with _errors():
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=bucket, Prefix=object_key(volume_id, folder)
            )
            for page in pages:
                for item in page.get("Contents", []):
                    batch.append({"Key": item["Key"]})
                    if len(batch) == DELETE_BATCH:
                        deleted += _delete_objects(self._client, bucket, batch)
                        batch = []
            if batch:
                deleted += _delete_objects(self._client, bucket, batch)
        return deleted


def _delete_objects(client: S3Client, bucket: str, objects: list[ObjectIdentifierTypeDef]) -> int:
    response = client.delete_objects(Bucket=bucket, Delete={"Objects": objects, "Quiet": True})
    # Failures come back per object in a 200 response, not as an exception.
    for failure in response.get("Errors", []):
        raise ObjectStorageError(f"Could not delete a file: {failure.get('Message')}")
    return len(objects)


def _entry(path: str, size: int, modified_at: Any, etag: str) -> VolumeEntry:
    return VolumeEntry(
        path=path, folder=False, size=size, modified_at=modified_at, etag=etag.strip('"')
    )


@contextmanager
def _errors(path: str | None = None) -> Generator[None]:
    """S3 errors as the services know them, with no bucket name or key in the message."""
    try:
        yield
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "unknown")
        if path is not None and code in MISSING:
            raise VolumeObjectNotFoundError(f"No file at '{path}'") from exc
        raise ObjectStorageError(f"Object storage returned {code}") from exc
    except BotoCoreError as exc:
        raise ObjectStorageError(f"Object storage is unreachable ({type(exc).__name__})") from exc
