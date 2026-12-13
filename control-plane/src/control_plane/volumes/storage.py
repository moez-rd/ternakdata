"""VolumeStorage on RustFS: the only code that reaches RustFS for volumes.

Takes paths that volumes/paths.py has checked, builds keys only through it, and returns
entries with nothing specific to S3. A directory table later would be another
VolumeStorage, not changes across the callers.

Bytes stream through without being held whole: parts and downloads go over HTTP, signed
in their headers (not in the URL, which logs show), with the body unsigned.
"""

import uuid
from collections.abc import AsyncIterator, Generator, Sequence
from contextlib import contextmanager
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlencode

import httpx
from anyio import to_thread
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.credentials import Credentials
from botocore.exceptions import BotoCoreError, ClientError

from control_plane.errors import InvalidRequestError
from control_plane.ports import (
    ObjectStorageError,
    VolumeDownload,
    VolumeEntry,
    VolumeListing,
    VolumeObjectNotFoundError,
    VolumePart,
    VolumeRangeError,
    VolumeUploadNotFoundError,
)
from control_plane.volumes.paths import object_key

if TYPE_CHECKING:
    from types_boto3_s3 import S3Client
    from types_boto3_s3.type_defs import ObjectIdentifierTypeDef, PartTypeDef

# DeleteObjects accepts at most this many keys per request.
DELETE_BATCH = 1000
MISSING = ("404", "NoSuchKey", "NotFound")
NO_UPLOAD = "NoSuchUpload"
# Streamed bodies are not hashed into the signature: that would mean reading them twice.
UNSIGNED_BODY = Config(s3={"payload_signing_enabled": False})


class S3VolumeStorage:
    """The boto3 client blocks, so its calls run in worker threads; `http` streams bytes."""

    def __init__(
        self, client: S3Client, http: httpx.AsyncClient, access_key: str, secret_key: str
    ) -> None:
        self._client = client
        self._http = http
        self._signer = S3SigV4Auth(
            Credentials(access_key, secret_key), "s3", client.meta.region_name
        )

    async def list(
        self, bucket: str, volume_id: uuid.UUID, folder: str, cursor: str | None, limit: int
    ) -> VolumeListing:
        return await to_thread.run_sync(self._list, bucket, volume_id, folder, cursor, limit)

    async def head(self, bucket: str, volume_id: uuid.UUID, path: str) -> VolumeEntry:
        return await to_thread.run_sync(self._head, bucket, volume_id, path)

    async def download(
        self, bucket: str, volume_id: uuid.UUID, path: str, byte_range: str | None
    ) -> VolumeDownload:
        headers = {"Range": byte_range} if byte_range else {}
        request = self._request("GET", bucket, object_key(volume_id, path), {}, headers)
        with _http_errors():
            response = await self._http.send(request, stream=True)
        if response.status_code not in (200, 206):
            await response.aclose()
            if response.status_code == 404:
                raise VolumeObjectNotFoundError(f"No file at '{path}'")
            if response.status_code == 416:
                raise VolumeRangeError("The range starts past the end of the file")
            raise ObjectStorageError(f"Object storage returned {response.status_code}")
        return VolumeDownload(
            body=_stream(response),
            length=int(response.headers["content-length"]),
            content_range=response.headers.get("content-range"),
            etag=response.headers["etag"].strip('"'),
            modified_at=parsedate_to_datetime(response.headers["last-modified"]),
        )

    async def write(self, bucket: str, volume_id: uuid.UUID, path: str, data: bytes) -> VolumeEntry:
        return await to_thread.run_sync(self._write, bucket, volume_id, path, data)

    async def delete_file(self, bucket: str, volume_id: uuid.UUID, path: str) -> None:
        await to_thread.run_sync(self._delete_file, bucket, volume_id, path)

    async def delete_folder(self, bucket: str, volume_id: uuid.UUID, folder: str) -> int:
        return await to_thread.run_sync(self._delete_folder, bucket, volume_id, folder)

    async def start_upload(self, bucket: str, volume_id: uuid.UUID, path: str) -> str:
        return await to_thread.run_sync(self._start_upload, bucket, volume_id, path)

    async def send_part(
        self,
        bucket: str,
        volume_id: uuid.UUID,
        path: str,
        upload_id: str,
        number: int,
        length: int,
        body: AsyncIterator[bytes],
    ) -> None:
        request = self._request(
            "PUT",
            bucket,
            object_key(volume_id, path),
            {"partNumber": str(number), "uploadId": upload_id},
            {"Content-Length": str(length)},
            _exactly(body, length, number),
        )
        try:
            response = await self._http.send(request)
        except httpx.HTTPError as exc:
            raise ObjectStorageError(
                f"Object storage is unreachable ({type(exc).__name__})"
            ) from exc
        if response.status_code == 404:
            raise VolumeUploadNotFoundError("The upload is gone")
        if response.status_code != 200:
            raise ObjectStorageError(f"Object storage returned {response.status_code}")

    async def list_parts(
        self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str
    ) -> Sequence[VolumePart]:
        parts = await to_thread.run_sync(self._parts, bucket, volume_id, path, upload_id)
        return [VolumePart(number=part["PartNumber"], size=part["Size"]) for part in parts]

    async def complete_upload(
        self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str
    ) -> VolumeEntry:
        return await to_thread.run_sync(self._complete_upload, bucket, volume_id, path, upload_id)

    async def abort_upload(
        self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str
    ) -> None:
        await to_thread.run_sync(self._abort_upload, bucket, volume_id, path, upload_id)

    def _request(
        self,
        method: str,
        bucket: str,
        key: str,
        query: dict[str, str],
        headers: dict[str, str],
        body: AsyncIterator[bytes] | None = None,
    ) -> httpx.Request:
        url = f"{self._client.meta.endpoint_url}/{bucket}/{quote(key, safe='/~')}"
        if query:
            url += "?" + urlencode(sorted(query.items()), quote_via=quote)
        signing = AWSRequest(method=method, url=url, headers=headers)
        signing.context["client_config"] = UNSIGNED_BODY
        self._signer.add_auth(signing)
        return self._http.build_request(
            method, url, headers=dict(signing.headers.items()), content=body
        )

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

    def _start_upload(self, bucket: str, volume_id: uuid.UUID, path: str) -> str:
        with _errors():
            started = self._client.create_multipart_upload(
                Bucket=bucket, Key=object_key(volume_id, path)
            )
        return started["UploadId"]

    def _parts(
        self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str
    ) -> Sequence[PartTypeDef]:
        return _list_parts(self._client, bucket, object_key(volume_id, path), upload_id)

    def _complete_upload(
        self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str
    ) -> VolumeEntry:
        parts = self._parts(bucket, volume_id, path, upload_id)
        with _errors(upload=True):
            self._client.complete_multipart_upload(
                Bucket=bucket,
                Key=object_key(volume_id, path),
                UploadId=upload_id,
                MultipartUpload={
                    "Parts": [
                        {"PartNumber": part["PartNumber"], "ETag": part["ETag"]} for part in parts
                    ]
                },
            )
        return self._head(bucket, volume_id, path)

    def _abort_upload(self, bucket: str, volume_id: uuid.UUID, path: str, upload_id: str) -> None:
        try:
            with _errors(upload=True):
                self._client.abort_multipart_upload(
                    Bucket=bucket, Key=object_key(volume_id, path), UploadId=upload_id
                )
        except VolumeUploadNotFoundError:
            pass


def _list_parts(client: S3Client, bucket: str, key: str, upload_id: str) -> list[PartTypeDef]:
    parts: list[PartTypeDef] = []
    with _errors(upload=True):
        pages = client.get_paginator("list_parts").paginate(
            Bucket=bucket, Key=key, UploadId=upload_id
        )
        for page in pages:
            parts += page.get("Parts", [])
    return parts


async def _exactly(body: AsyncIterator[bytes], length: int, number: int) -> AsyncIterator[bytes]:
    """`body`, failing as soon as it turns out not to be `length` bytes long."""
    sent = 0
    async for chunk in body:
        sent += len(chunk)
        if sent > length:
            break
        yield chunk
    if sent != length:
        raise InvalidRequestError(f"Part {number} is not {length} bytes long")


async def _stream(response: httpx.Response) -> AsyncIterator[bytes]:
    try:
        async for chunk in response.aiter_bytes():
            yield chunk
    finally:
        await response.aclose()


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
def _errors(path: str | None = None, *, upload: bool = False) -> Generator[None]:
    """S3 errors as the services know them, with no bucket name or key in the message."""
    try:
        yield
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "unknown")
        if path is not None and code in MISSING:
            raise VolumeObjectNotFoundError(f"No file at '{path}'") from exc
        if upload and code == NO_UPLOAD:
            raise VolumeUploadNotFoundError("The upload is gone") from exc
        raise ObjectStorageError(f"Object storage returned {code}") from exc
    except BotoCoreError as exc:
        raise ObjectStorageError(f"Object storage is unreachable ({type(exc).__name__})") from exc


@contextmanager
def _http_errors() -> Generator[None]:
    try:
        yield
    except httpx.HTTPError as exc:
        raise ObjectStorageError(f"Object storage is unreachable ({type(exc).__name__})") from exc
