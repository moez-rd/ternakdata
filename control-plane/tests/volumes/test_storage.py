"""S3VolumeStorage against a real RustFS (TEST_RUSTFS_*, see tests/test_s3_setup.py)."""

import uuid
from collections.abc import AsyncGenerator, AsyncIterator

import httpx
import pytest

from control_plane.errors import InvalidRequestError
from control_plane.ports import (
    VolumeObjectNotFoundError,
    VolumePart,
    VolumeRangeError,
    VolumeStorage,
    VolumeUploadNotFoundError,
)
from control_plane.s3.client import create_s3_client
from control_plane.volumes.storage import S3VolumeStorage
from tests.test_s3_setup import LIVE, live

pytestmark = [pytest.mark.anyio, live]

VOLUME = uuid.uuid7()
OTHER = uuid.uuid7()
TABLE_FILE = "shop_raw/orders/data/0.parquet"
# The smallest part S3 accepts, but for the last.
PART = 5 * 1024 * 1024


async def chunks(data: bytes, size: int = 64 * 1024) -> AsyncIterator[bytes]:
    for start in range(0, len(data), size):
        yield data[start : start + size]


async def read(
    storage: VolumeStorage, bucket: str, path: str, byte_range: str | None = None
) -> bytes:
    download = await storage.download(bucket, VOLUME, path, byte_range)
    return b"".join([chunk async for chunk in download.body])


async def upload(
    storage: VolumeStorage, bucket: str, volume_id: uuid.UUID, path: str, data: bytes
) -> None:
    upload_id = await storage.start_upload(bucket, volume_id, path)
    await storage.send_part(bucket, volume_id, path, upload_id, 1, len(data), chunks(data))
    await storage.complete_upload(bucket, volume_id, path, upload_id)


@pytest.fixture
async def bucket() -> AsyncGenerator[tuple[S3VolumeStorage, str]]:
    client = create_s3_client(
        str(LIVE["URL"]), "us-east-1", str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"])
    )
    name = f"ternakdata-test-{uuid.uuid4().hex[:12]}"
    client.create_bucket(Bucket=name)
    client.put_object(Bucket=name, Key=TABLE_FILE, Body=b"rows")
    try:
        async with httpx.AsyncClient() as http:
            yield (
                S3VolumeStorage(client, http, str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"])),
                name,
            )
    finally:
        for upload in client.list_multipart_uploads(Bucket=name).get("Uploads", []):
            client.abort_multipart_upload(
                Bucket=name, Key=upload["Key"], UploadId=upload["UploadId"]
            )
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=name):
            for item in page.get("Contents", []):
                client.delete_object(Bucket=name, Key=item["Key"])
        client.delete_bucket(Bucket=name)


async def test_files_round_trip_and_list_one_level_in_pages(
    bucket: tuple[S3VolumeStorage, str],
) -> None:
    storage, name = bucket
    for path in ("b.csv", "a.csv", "raw/2026/x.csv", "raw/y.csv", "z/1", "Grüße q1;%+&=.csv"):
        await upload(storage, name, VOLUME, path, path.encode())
    await upload(storage, name, OTHER, "secret.csv", b"other volume")

    first = await storage.list(name, VOLUME, "", None, 2)
    seen = [e.path for e in first.entries]
    cursor = first.cursor
    while cursor:
        page = await storage.list(name, VOLUME, "", cursor, 2)
        seen += [e.path for e in page.entries]
        cursor = page.cursor
    raw = await storage.list(name, VOLUME, "raw/", None, 10)

    assert sorted(seen) == ["Grüße q1;%+&=.csv", "a.csv", "b.csv", "raw/", "z/"]
    assert await read(storage, name, "Grüße q1;%+&=.csv") == "Grüße q1;%+&=.csv".encode()
    assert [(e.path, e.folder) for e in raw.entries] == [("raw/2026/", True), ("raw/y.csv", False)]
    file = await storage.head(name, VOLUME, "raw/y.csv")
    assert (file.size, file.folder) == (9, False)
    assert file.etag and '"' not in file.etag and file.modified_at
    assert await read(storage, name, "raw/y.csv") == b"raw/y.csv"
    assert await read(storage, name, "raw/y.csv", "bytes=4-") == b"y.csv"
    partial = await storage.download(name, VOLUME, "raw/y.csv", "bytes=0-2")
    assert (partial.length, partial.content_range) == (3, "bytes 0-2/9")
    assert b"".join([chunk async for chunk in partial.body]) == b"raw"
    with pytest.raises(VolumeRangeError):
        await storage.download(name, VOLUME, "raw/y.csv", "bytes=100-")


async def test_missing_files_are_not_found(bucket: tuple[S3VolumeStorage, str]) -> None:
    storage, name = bucket

    with pytest.raises(VolumeObjectNotFoundError):
        await storage.head(name, VOLUME, "missing.csv")
    with pytest.raises(VolumeObjectNotFoundError):
        await storage.delete_file(name, VOLUME, "missing.csv")
    with pytest.raises(VolumeObjectNotFoundError):
        await storage.download(name, VOLUME, "missing.csv", None)


async def test_deletes_stay_in_their_folder_and_volume(
    bucket: tuple[S3VolumeStorage, str],
) -> None:
    storage, name = bucket
    for path in ("raw/a", "raw/2026/b", "rawer/c", "d"):
        await upload(storage, name, VOLUME, path, b"x")
    await upload(storage, name, OTHER, "raw/a", b"x")

    assert await storage.delete_folder(name, VOLUME, "raw/") == 2
    await storage.delete_file(name, VOLUME, "d")
    assert [e.path for e in (await storage.list(name, VOLUME, "", None, 10)).entries] == ["rawer/"]
    assert await storage.delete_folder(name, VOLUME, "") == 1

    assert [e.path for e in (await storage.list(name, OTHER, "", None, 10)).entries] == ["raw/"]
    client = storage._client  # noqa: SLF001
    assert client.head_object(Bucket=name, Key=TABLE_FILE)["ContentLength"] == 4


async def test_uploads_in_parts_resume_after_a_failed_part(
    bucket: tuple[S3VolumeStorage, str],
) -> None:
    storage, name = bucket
    data = bytes(range(256)) * (PART // 256) + b"tail"
    upload = await storage.start_upload(name, VOLUME, "big.bin")

    with pytest.raises(InvalidRequestError):
        await storage.send_part(name, VOLUME, "big.bin", upload, 1, PART, chunks(data[:100]))
    assert await storage.list_parts(name, VOLUME, "big.bin", upload) == []
    await storage.send_part(name, VOLUME, "big.bin", upload, 2, 4, chunks(b"tail"))
    await storage.send_part(name, VOLUME, "big.bin", upload, 1, PART, chunks(data[:PART]))
    assert await storage.list_parts(name, VOLUME, "big.bin", upload) == [
        VolumePart(1, PART),
        VolumePart(2, 4),
    ]
    entry = await storage.complete_upload(name, VOLUME, "big.bin", upload)

    assert entry.size == len(data)
    assert await read(storage, name, "big.bin") == data
    with pytest.raises(VolumeUploadNotFoundError):
        await storage.list_parts(name, VOLUME, "big.bin", upload)


async def test_empty_files_and_aborted_uploads(bucket: tuple[S3VolumeStorage, str]) -> None:
    storage, name = bucket
    empty = await storage.start_upload(name, VOLUME, "empty.csv")
    dropped = await storage.start_upload(name, VOLUME, "dropped.csv")

    await storage.send_part(name, VOLUME, "empty.csv", empty, 1, 0, chunks(b""))
    assert (await storage.complete_upload(name, VOLUME, "empty.csv", empty)).size == 0
    await storage.send_part(name, VOLUME, "dropped.csv", dropped, 1, 3, chunks(b"abc"))
    await storage.abort_upload(name, VOLUME, "dropped.csv", dropped)
    await storage.abort_upload(name, VOLUME, "dropped.csv", dropped)

    with pytest.raises(VolumeUploadNotFoundError):
        await storage.send_part(name, VOLUME, "dropped.csv", dropped, 1, 3, chunks(b"abc"))
    assert [e.path for e in (await storage.list(name, VOLUME, "", None, 10)).entries] == [
        "empty.csv"
    ]
