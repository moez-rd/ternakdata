from datetime import UTC, datetime
from uuid import UUID

import httpx
import pytest

from tests.conftest import FakeCatalogServer, FakeVolumeStorage

pytestmark = pytest.mark.anyio

CATALOG = "/api/v1/projects/sales/catalogs/prod"
VOLUMES = f"{CATALOG}/volumes"
LANDING = f"{VOLUMES}/shop_raw/landing"
NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
async def prod(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})
    await client.post(
        "/api/v1/projects/sales/catalogs", json={"slug": "prod", "display_name": "Production"}
    )


async def create(
    client: httpx.AsyncClient, name: str = "landing", namespace: str = "shop_raw"
) -> httpx.Response:
    return await client.post(VOLUMES, json={"namespace": namespace, "name": name})


async def bucket_and_id(client: httpx.AsyncClient) -> tuple[str, UUID]:
    catalog = (await client.get(CATALOG)).json()
    volume = (await client.get(LANDING)).json()
    return catalog["bucket"], UUID(volume["id"])


async def put(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage, *paths: str
) -> tuple[str, UUID]:
    bucket, volume_id = await bucket_and_id(client)
    for path in paths:
        await volume_storage.write(bucket, volume_id, path, path.encode())
    return bucket, volume_id


async def test_create_makes_the_namespace_and_gives_the_logical_path(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    created = await create(client)

    assert created.status_code == 201
    body = created.json()
    assert (body["catalog"], body["namespace"], body["name"]) == ("prod", "shop_raw", "landing")
    assert body["path"] == "volume://prod/shop_raw/landing/"
    catalog_id = UUID((await client.get(CATALOG)).json()["id"])
    assert ("shop_raw",) in catalog_server.contents[catalog_id]
    assert (await client.get(LANDING)).json() == body


async def test_names_are_unique_per_namespace(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await create(client)).status_code == 409
    assert (await create(client, namespace="other")).status_code == 201


@pytest.mark.parametrize("name", ["Landing", "land-ing", "1st", "a" * 64, ""])
async def test_invalid_name_is_rejected(client: httpx.AsyncClient, name: str) -> None:
    assert (await create(client, name=name)).status_code == 422


async def test_list_by_namespace(client: httpx.AsyncClient) -> None:
    await create(client, "landing")
    await create(client, "exports")
    await create(client, "inbox", namespace="other")

    everything = (await client.get(VOLUMES)).json()
    in_shop_raw = (await client.get(VOLUMES, params={"namespace": "shop_raw"})).json()

    assert [(v["namespace"], v["name"]) for v in everything] == [
        ("other", "inbox"),
        ("shop_raw", "exports"),
        ("shop_raw", "landing"),
    ]
    assert [v["name"] for v in in_shop_raw] == ["exports", "landing"]


async def test_rename_moves_no_file(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await create(client)
    _, volume_id = await put(client, volume_storage, "a.csv")
    keys = volume_storage.keys()

    renamed = await client.patch(LANDING, json={"name": "inbox"})

    assert renamed.json()["path"] == "volume://prod/shop_raw/inbox/"
    assert volume_storage.keys() == keys == [f"volumes/{volume_id}/a.csv"]
    assert (await client.get(LANDING)).status_code == 404
    listed = (await client.get(f"{VOLUMES}/shop_raw/inbox/folders")).json()
    assert [e["path"] for e in listed["entries"]] == ["volume://prod/shop_raw/inbox/a.csv"]


async def test_delete_deletes_its_files_and_only_its_own(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await create(client)
    await create(client, "exports")
    await put(client, volume_storage, "a.csv", "raw/b.csv")
    catalog = (await client.get(CATALOG)).json()
    exports = UUID((await client.get(f"{VOLUMES}/shop_raw/exports")).json()["id"])
    await volume_storage.write(catalog["bucket"], exports, "keep.csv", b"x")

    assert (await client.delete(LANDING, params={"confirm_name": "wrong"})).status_code == 400
    deleted = await client.delete(LANDING, params={"confirm_name": "landing"})

    assert deleted.status_code == 204
    assert (await client.get(LANDING)).status_code == 404
    assert volume_storage.keys() == [f"volumes/{exports}/keep.csv"]


async def test_deleting_the_catalog_deletes_its_volumes(client: httpx.AsyncClient) -> None:
    await create(client)

    await client.delete(CATALOG, params={"confirm_slug": "prod"})
    await client.post(
        "/api/v1/projects/sales/catalogs", json={"slug": "prod", "display_name": "Production"}
    )

    assert (await client.get(VOLUMES)).json() == []


async def test_list_one_folder_level_with_a_cursor(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await create(client)
    await put(client, volume_storage, "b.csv", "a.csv", "raw/2026/x.csv", "raw/y.csv", "z/1")

    first = (await client.get(f"{LANDING}/folders", params={"limit": 2})).json()
    rest = (
        await client.get(f"{LANDING}/folders", params={"limit": 2, "cursor": first["cursor"]})
    ).json()
    raw = (await client.get(f"{LANDING}/folders", params={"path": "raw"})).json()

    assert [e["name"] for e in first["entries"]] == ["a.csv", "b.csv"]
    assert [e["name"] for e in rest["entries"]] == ["raw/", "z/"]
    assert rest["cursor"] is None
    assert raw["entries"][0] == {
        "name": "2026/",
        "path": "volume://prod/shop_raw/landing/raw/2026/",
        "folder": True,
        "size": None,
        "modified_at": None,
        "etag": None,
    }
    file = raw["entries"][1]
    assert (file["name"], file["path"], file["folder"], file["size"]) == (
        "y.csv",
        "volume://prod/shop_raw/landing/raw/y.csv",
        False,
        9,
    )
    assert file["etag"] and file["modified_at"]
    assert set(file) == {"name", "path", "folder", "size", "modified_at", "etag"}


async def test_file_details_and_delete(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await create(client)
    await put(client, volume_storage, "raw/a.csv")

    found = await client.get(f"{LANDING}/files", params={"path": "raw/a.csv"})
    assert (found.status_code, found.json()["size"]) == (200, 9)

    assert (
        await client.delete(f"{LANDING}/files", params={"path": "raw/a.csv"})
    ).status_code == 204
    assert (await client.get(f"{LANDING}/files", params={"path": "raw/a.csv"})).status_code == 404
    assert (
        await client.delete(f"{LANDING}/files", params={"path": "raw/a.csv"})
    ).status_code == 404


async def test_delete_a_folder_and_everything_in_it(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage
) -> None:
    await create(client)
    _, volume_id = await put(client, volume_storage, "raw/a", "raw/2026/b", "rawer/c", "d")

    deleted = await client.delete(f"{LANDING}/folders", params={"path": "raw"})

    assert deleted.json() == {"deleted_files": 2}
    assert volume_storage.keys() == [f"volumes/{volume_id}/d", f"volumes/{volume_id}/rawer/c"]
    assert (await client.delete(f"{LANDING}/folders", params={"path": "raw"})).status_code == 404
    assert (await client.delete(f"{LANDING}/folders", params={"path": ""})).status_code == 409


@pytest.mark.parametrize(
    "path",
    ["../other/a.csv", "%2e%2e/a.csv", "/a.csv", "a\\b", "a//b", "a/\x00"],
)
async def test_paths_cannot_leave_the_volume(
    client: httpx.AsyncClient, volume_storage: FakeVolumeStorage, path: str
) -> None:
    await create(client)
    await create(client, "other")
    bucket, _ = await put(client, volume_storage, "a.csv")
    other = UUID((await client.get(f"{VOLUMES}/shop_raw/other")).json()["id"])
    await volume_storage.write(bucket, other, "a.csv", b"secret")
    # A table's file in the same bucket.
    volume_storage.objects[(bucket, "shop_raw/orders/data/0.parquet")] = (b"rows", NOW)
    keys = volume_storage.keys()

    for method, endpoint in [
        ("GET", "files"),
        ("DELETE", "files"),
        ("GET", "folders"),
        ("DELETE", "folders"),
    ]:
        response = await client.request(method, f"{LANDING}/{endpoint}", params={"path": path})
        assert response.status_code == 400, (method, endpoint)
    assert volume_storage.keys() == keys


async def test_a_volume_of_another_project_is_not_found(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.get("/api/v1/projects/other/catalogs/prod/volumes")).status_code == 404
    assert (await client.get(f"{VOLUMES}/shop_raw/missing/folders")).status_code == 404
