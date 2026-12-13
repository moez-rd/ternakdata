"""S3VolumeStorage against a real RustFS (TEST_RUSTFS_*, see tests/test_s3_setup.py)."""

import uuid
from collections.abc import AsyncGenerator

import pytest

from control_plane.ports import VolumeObjectNotFoundError
from control_plane.s3.client import create_s3_client
from control_plane.volumes.storage import S3VolumeStorage
from tests.test_s3_setup import LIVE, live

pytestmark = [pytest.mark.anyio, live]

VOLUME = uuid.uuid7()
OTHER = uuid.uuid7()
TABLE_FILE = "shop_raw/orders/data/0.parquet"


@pytest.fixture
async def bucket() -> AsyncGenerator[tuple[S3VolumeStorage, str]]:
    client = create_s3_client(
        str(LIVE["URL"]), "us-east-1", str(LIVE["ACCESS_KEY"]), str(LIVE["SECRET_KEY"])
    )
    name = f"ternakdata-test-{uuid.uuid4().hex[:12]}"
    client.create_bucket(Bucket=name)
    client.put_object(Bucket=name, Key=TABLE_FILE, Body=b"rows")
    try:
        yield S3VolumeStorage(client), name
    finally:
        for page in client.get_paginator("list_objects_v2").paginate(Bucket=name):
            for item in page.get("Contents", []):
                client.delete_object(Bucket=name, Key=item["Key"])
        client.delete_bucket(Bucket=name)


async def test_files_round_trip_and_list_one_level_in_pages(
    bucket: tuple[S3VolumeStorage, str],
) -> None:
    storage, name = bucket
    for path in ("b.csv", "a.csv", "raw/2026/x.csv", "raw/y.csv", "z/1"):
        await storage.write(name, VOLUME, path, path.encode())
    await storage.write(name, OTHER, "secret.csv", b"other volume")

    first = await storage.list(name, VOLUME, "", None, 2)
    seen = [e.path for e in first.entries]
    cursor = first.cursor
    while cursor:
        page = await storage.list(name, VOLUME, "", cursor, 2)
        seen += [e.path for e in page.entries]
        cursor = page.cursor
    raw = await storage.list(name, VOLUME, "raw/", None, 10)

    assert sorted(seen) == ["a.csv", "b.csv", "raw/", "z/"]
    assert [(e.path, e.folder) for e in raw.entries] == [("raw/2026/", True), ("raw/y.csv", False)]
    file = await storage.head(name, VOLUME, "raw/y.csv")
    assert (file.size, file.folder) == (9, False)
    assert file.etag and '"' not in file.etag and file.modified_at
    assert b"".join([chunk async for chunk in storage.read(name, VOLUME, "raw/y.csv")]) == (
        b"raw/y.csv"
    )


async def test_missing_files_are_not_found(bucket: tuple[S3VolumeStorage, str]) -> None:
    storage, name = bucket

    with pytest.raises(VolumeObjectNotFoundError):
        await storage.head(name, VOLUME, "missing.csv")
    with pytest.raises(VolumeObjectNotFoundError):
        await storage.delete_file(name, VOLUME, "missing.csv")
    with pytest.raises(VolumeObjectNotFoundError):
        _ = [chunk async for chunk in storage.read(name, VOLUME, "missing.csv")]


async def test_deletes_stay_in_their_folder_and_volume(
    bucket: tuple[S3VolumeStorage, str],
) -> None:
    storage, name = bucket
    for path in ("raw/a", "raw/2026/b", "rawer/c", "d"):
        await storage.write(name, VOLUME, path, b"x")
    await storage.write(name, OTHER, "raw/a", b"x")

    assert await storage.delete_folder(name, VOLUME, "raw/") == 2
    await storage.delete_file(name, VOLUME, "d")
    assert [e.path for e in (await storage.list(name, VOLUME, "", None, 10)).entries] == ["rawer/"]
    assert await storage.delete_folder(name, VOLUME, "") == 1

    assert [e.path for e in (await storage.list(name, OTHER, "", None, 10)).entries] == ["raw/"]
    client = storage._client  # noqa: SLF001
    assert client.head_object(Bucket=name, Key=TABLE_FILE)["ContentLength"] == 4
