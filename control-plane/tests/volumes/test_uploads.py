"""Uploads in parts and downloads, through the API. Parts are 10 bytes here (UPLOAD_LIMITS)."""

from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.volumes.models import VolumeUpload
from control_plane.volumes.uploads import abort_expired_uploads
from tests.conftest import FakeVolumeStorage
from tests.volumes.test_paths import ESCAPES
from tests.volumes.test_router import LANDING, create, put

pytestmark = pytest.mark.anyio

UPLOADS = f"{LANDING}/uploads"
CONTENT = f"{LANDING}/files/content"
DATA = b"0123456789abcdefghijKLMNO"  # 25 bytes: parts of 10, 10 and 5


@pytest.fixture(autouse=True)
async def landing(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})
    await client.post(
        "/api/v1/projects/sales/catalogs", json={"slug": "prod", "display_name": "Production"}
    )
    await create(client)


async def start(client: httpx.AsyncClient, path: str = "raw/a.csv", size: int = 25) -> str:
    response = await client.post(UPLOADS, json={"path": path, "size": size})
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def send(client: httpx.AsyncClient, upload: str, number: int, data: bytes) -> httpx.Response:
    return await client.put(f"{UPLOADS}/{upload}/parts/{number}", content=data)


async def test_a_file_uploads_in_parts_and_downloads(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    response = await client.post(UPLOADS, json={"path": "raw/a.csv", "size": 25})
    upload = response.json()
    assert (upload["path"], upload["part_size"], upload["parts"], upload["received"]) == (
        "volume://prod/shop_raw/landing/raw/a.csv",
        10,
        3,
        [],
    )

    for number, part in [(3, DATA[20:]), (1, DATA[:10]), (2, DATA[10:20])]:
        assert (await send(client, upload["id"], number, part)).status_code == 204
    assert (await client.get(f"{UPLOADS}/{upload['id']}")).json()["received"] == [1, 2, 3]
    completed = await client.post(f"{UPLOADS}/{upload['id']}/complete")

    assert completed.status_code == 200
    assert (completed.json()["path"], completed.json()["size"]) == (upload["path"], 25)
    assert (await client.get(CONTENT, params={"path": "raw/a.csv"})).content == DATA
    assert volume_storage.uploads == {}
    assert (await client.get(f"{UPLOADS}/{upload['id']}")).status_code == 404


async def test_an_empty_file_is_one_empty_part(client: httpx.AsyncClient) -> None:
    upload = await start(client, "empty.csv", 0)

    assert (await send(client, upload, 1, b"")).status_code == 204
    assert (await client.post(f"{UPLOADS}/{upload}/complete")).json()["size"] == 0


async def test_an_upload_resumes_after_a_failed_part(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    upload = await start(client)
    await send(client, upload, 1, DATA[:10])
    volume_storage.fail_part = 2

    assert (await send(client, upload, 2, DATA[10:20])).status_code == 502
    resumed = (await client.get(f"{UPLOADS}/{upload}")).json()
    assert resumed["received"] == [1]
    missing = await client.post(f"{UPLOADS}/{upload}/complete")
    assert missing.status_code == 400
    assert "2, 3" in missing.json()["detail"]
    for number in (2, 3):
        await send(client, upload, number, DATA[(number - 1) * 10 : number * 10])

    assert (await client.post(f"{UPLOADS}/{upload}/complete")).status_code == 200
    assert (await client.get(CONTENT, params={"path": "raw/a.csv"})).content == DATA


async def test_parts_must_have_their_size_and_number(client: httpx.AsyncClient) -> None:
    upload = await start(client)

    assert (await send(client, upload, 1, DATA[:9])).status_code == 400
    assert (await send(client, upload, 3, DATA[20:])).status_code == 204
    assert (await send(client, upload, 3, DATA[:10])).status_code == 400
    assert (await send(client, upload, 4, DATA[:5])).status_code == 400
    assert (await send(client, upload, 0, DATA[:10])).status_code == 422


@pytest.mark.parametrize("path", [*ESCAPES, "raw/", ""])
async def test_upload_paths_cannot_leave_the_volume(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage, path: str
) -> None:
    response = await client.post(UPLOADS, json={"path": path, "size": 1})

    assert response.status_code == 400
    assert volume_storage.uploads == {}


async def test_uploads_have_limits(client: httpx.AsyncClient) -> None:
    too_big = await client.post(UPLOADS, json={"path": "big.bin", "size": 101})
    first, _ = await start(client, "a"), await start(client, "b")
    third = await client.post(UPLOADS, json={"path": "c", "size": 1})
    await client.delete(f"{UPLOADS}/{first}")

    assert too_big.status_code == 400
    assert third.status_code == 409
    assert (await client.post(UPLOADS, json={"path": "c", "size": 1})).status_code == 201


async def test_an_aborted_upload_is_gone(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    upload = await start(client)
    await send(client, upload, 1, DATA[:10])

    assert (await client.delete(f"{UPLOADS}/{upload}")).status_code == 204
    assert volume_storage.uploads == {}
    assert (await send(client, upload, 2, DATA[10:20])).status_code == 404
    assert (await client.post(f"{UPLOADS}/{upload}/complete")).status_code == 404


async def test_expired_uploads_are_aborted(
    client: httpx.AsyncClient, session: AsyncSession, volume_storage: FakeVolumeStorage
) -> None:
    old, fresh = await start(client, "old.csv"), await start(client, "fresh.csv")
    await session.execute(
        update(VolumeUpload)
        .where(VolumeUpload.path == "old.csv")
        .values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    await session.commit()

    assert (await send(client, old, 1, DATA[:10])).status_code == 404
    assert await abort_expired_uploads(lambda: nullcontext(session), volume_storage) == 1
    assert [key.split("-", 2)[2] for key in volume_storage.uploads] == ["fresh.csv"]
    assert (await send(client, fresh, 1, DATA[:10])).status_code == 204


async def test_deleting_the_volume_aborts_its_uploads(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await start(client)

    await client.delete(LANDING, params={"confirm_name": "landing"})

    assert volume_storage.uploads == {}


async def test_downloads_pass_a_range_on(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await put(client, volume_storage, "raw/range.csv")

    partial = await client.get(
        CONTENT, params={"path": "raw/range.csv"}, headers={"Range": "bytes=4-6"}
    )
    several = await client.get(
        CONTENT, params={"path": "raw/range.csv"}, headers={"Range": "bytes=0-1,4-5"}
    )
    past = await client.get(
        CONTENT, params={"path": "raw/range.csv"}, headers={"Range": "bytes=99-"}
    )

    assert (partial.status_code, partial.content) == (206, b"ran")
    assert partial.headers["content-range"] == "bytes 4-6/13"
    assert partial.headers["accept-ranges"] == "bytes"
    assert (several.status_code, several.content) == (200, b"raw/range.csv")
    assert past.status_code == 416
    missing = await client.get(CONTENT, params={"path": "raw/none.csv"})
    assert missing.status_code == 404


@pytest.mark.parametrize(
    ("path", "media_type", "disposition"),
    [
        ("page.html", "application/octet-stream", "attachment"),
        ("logo.svg", "application/octet-stream", "attachment"),
        ("data.csv", "application/octet-stream", "attachment"),
        ("noext", "application/octet-stream", "attachment"),
        ("photo.PNG", "image/png", "inline"),
        ("photo.jpeg", "image/jpeg", "inline"),
        ("photo.webp", "image/webp", "inline"),
        ("report.pdf", "application/pdf", "inline"),
    ],
)
async def test_only_safe_types_show_in_the_browser(
    client: httpx.AsyncClient,
    volume_storage: FakeVolumeStorage,
    path: str,
    media_type: str,
    disposition: str,
) -> None:
    await put(client, volume_storage, path)

    response = await client.get(CONTENT, params={"path": path})

    assert response.headers["content-type"] == media_type
    assert response.headers["content-disposition"].startswith(disposition + ";")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "sandbox"


async def test_download_names_survive_any_characters(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await put(client, volume_storage, 'raw/Grüße "q1";.csv')

    response = await client.get(CONTENT, params={"path": 'raw/Grüße "q1";.csv'})

    assert response.headers["content-disposition"] == (
        'attachment; filename="Gr__e _q1_;.csv"; '
        "filename*=UTF-8''Gr%C3%BC%C3%9Fe%20%22q1%22%3B.csv"
    )


async def test_download_paths_cannot_leave_the_volume(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    bucket, _ = await put(client, volume_storage)
    volume_storage.objects[(bucket, "shop_raw/orders/data/0.parquet")] = (
        b"rows",
        datetime.now(UTC),
    )

    for path in ESCAPES:
        assert (await client.get(CONTENT, params={"path": path})).status_code == 400
