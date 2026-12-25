"""What a check after a restore names, with tables stored as Iceberg stores them."""

from collections.abc import Sequence
from io import BytesIO
from typing import Any
from uuid import UUID, uuid7

import fastavro
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane import restore_check
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.ports import (
    CatalogServerError,
    Namespace,
    ObjectStorageError,
    StoredObject,
    VolumeListing,
)
from control_plane.projects.models import Project, ProjectStatus
from control_plane.restore_check import RestoreCheck
from control_plane.volumes.models import Volume
from tests.conftest import FakeCatalogServer, FakeObjectStorage, FakeVolumeStorage, make_table

pytestmark = pytest.mark.anyio

SHOP: Namespace = ("shop_raw",)
ADDED, DELETED = 1, 2


def avro(schema: dict[str, Any], records: list[dict[str, Any]]) -> bytes:
    out = BytesIO()
    fastavro.writer(out, schema, records, codec="deflate")
    return out.getvalue()


def record(name: str, **fields: Any) -> dict[str, Any]:
    return {
        "type": "record",
        "name": name,
        "fields": [{"name": field, "type": kind} for field, kind in fields.items()],
    }


MANIFEST_FILE = record("manifest_file", manifest_path="string", content="int")
MANIFEST_ENTRY = record(
    "manifest_entry", status="int", data_file=record("r2", content="int", file_path="string")
)


class Platform:
    """Two projects: sales with the catalogs lab and prod, and hr with lab."""

    def __init__(
        self,
        session: AsyncSession,
        catalog_server: FakeCatalogServer,
        object_storage: FakeObjectStorage,
        volume_storage: FakeVolumeStorage,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.object_storage = object_storage
        self.volume_storage = volume_storage
        self.told: list[str] = []
        sales, hr = (
            Project(id=uuid7(), display_name=name, status=ProjectStatus.ACTIVE)
            for name in ("sales", "hr")
        )
        self.lab, self.prod, self.hr_lab = (
            Catalog(
                id=uuid7(),
                project_id=project.id,
                sql_name=name,
                display_name=name,
                status=CatalogStatus.ACTIVE,
                bucket=f"ternakdata-{project.display_name}-{name}",
            )
            for project, name in ((sales, "lab"), (sales, "prod"), (hr, "lab"))
        )
        self.rows = [sales, hr, self.lab, self.prod, self.hr_lab]

    async def add_volume(self, name: str) -> Volume:
        volume = Volume(id=uuid7(), catalog=self.lab, namespace="shop_raw", name=name)
        self.session.add(volume)
        await self.session.flush()
        return volume

    def add_table(
        self,
        name: str,
        *,
        catalog: Catalog | None = None,
        data: Sequence[str] = ("0.parquet",),
        removed: Sequence[str] = (),
    ) -> str:
        """Adds a table, with its files, whose current snapshot has two manifests: of `data`, and
        of a file of deleted rows. Returns its folder."""
        catalog = catalog or self.lab
        folder = f"s3://{catalog.bucket}/{name}"
        entries = [(ADDED, 0, f"{folder}/data/{file}") for file in data]
        entries += [(DELETED, 0, f"{folder}/data/{file}") for file in removed]
        deletes = [(ADDED, 1, f"{folder}/data/deletes.parquet")]
        manifests = {f"{folder}/metadata/m0.avro": entries, f"{folder}/metadata/m1.avro": deletes}
        files = self.object_storage.files
        for manifest, listed in manifests.items():
            files[manifest] = avro(
                MANIFEST_ENTRY,
                [
                    {"status": status, "data_file": {"content": content, "file_path": path}}
                    for status, content, path in listed
                ],
            )
            files.update({path: b"rows" for status, _, path in listed if status != DELETED})
        files[f"{folder}/metadata/snap.avro"] = avro(
            MANIFEST_FILE,
            [{"manifest_path": path, "content": i} for i, path in enumerate(manifests)],
        )
        self.add_stored(name, "table", catalog, f"{folder}/metadata/snap.avro")
        return folder

    def add_view(self, name: str) -> str:
        self.add_stored(name, "view", self.lab)
        return f"s3://{self.lab.bucket}/{name}"

    def add_stored(
        self, name: str, kind: Any, catalog: Catalog, manifest_list: str | None = None
    ) -> None:
        metadata = f"s3://{catalog.bucket}/{name}/metadata/v1.json"
        self.object_storage.files[metadata] = b"{}"
        self.catalog_server.add_table(catalog.id, make_table(SHOP, name))
        self.catalog_server.stored[catalog.id, SHOP, name] = StoredObject(
            kind, metadata, manifest_list
        )

    def lose(self, location: str) -> None:
        del self.object_storage.files[location]

    async def check(self) -> list[str]:
        check = RestoreCheck(
            self.catalog_server, self.object_storage, self.volume_storage, self.told.append
        )
        return [str(broken) for broken in await check.run(self.session)]


@pytest.fixture
async def platform(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    volume_storage: FakeVolumeStorage,
) -> Platform:
    platform = Platform(session, catalog_server, object_storage, volume_storage)
    session.add_all(platform.rows[:2])
    await session.flush()
    session.add_all(platform.rows[2:])
    await session.flush()
    return platform


async def test_nothing_is_named_when_every_file_that_is_needed_now_is_there(
    platform: Platform,
) -> None:
    platform.add_table("orders", removed=["old.parquet"])
    platform.add_view("recent")
    platform.add_stored("never_filled", "table", platform.lab)
    await platform.add_volume("landing")

    assert await platform.check() == []
    assert platform.told[-1].endswith("3 tables and views, 1 volumes. Broken: 0")


@pytest.mark.parametrize(
    ("lost", "kind"),
    [
        ("metadata/v1.json", "metadata"),
        ("metadata/snap.avro", "metadata"),
        ("metadata/m0.avro", "metadata"),
        ("data/1.parquet", "data"),
        ("data/deletes.parquet", "data"),
    ],
)
async def test_a_table_with_a_missing_file_is_named_and_the_others_are_checked(
    platform: Platform, lost: str, kind: str
) -> None:
    for name in ("customers", "orders", "products"):
        platform.add_table(name, data=["0.parquet", "1.parquet"])
    platform.add_table("orders", catalog=platform.hr_lab)
    location = f"s3://ternakdata-sales-lab/orders/{lost}"
    platform.lose(location)

    assert await platform.check() == [
        f"project sales, table lab.shop_raw.orders: {kind} file {location} is missing"
    ]


async def test_a_view_without_its_metadata_is_named(platform: Platform) -> None:
    folder = platform.add_view("recent")
    platform.lose(f"{folder}/metadata/v1.json")

    assert await platform.check() == [
        f"project sales, view lab.shop_raw.recent: metadata file {folder}/metadata/v1.json "
        "is missing"
    ]


async def test_a_table_with_a_damaged_manifest_is_named(platform: Platform) -> None:
    folder = platform.add_table("orders")
    platform.object_storage.files[f"{folder}/metadata/m0.avro"] = b"damaged"

    (broken,) = await platform.check()

    assert broken.startswith("project sales, table lab.shop_raw.orders: cannot be read (")


async def test_a_volume_that_cannot_be_listed_is_named(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    await platform.add_volume("landing")
    damaged = await platform.add_volume("scans")
    platform.lose(platform.add_table("orders") + "/data/0.parquet")
    list_files = platform.volume_storage.list

    async def refuse(bucket: str, volume_id: UUID, *page: Any) -> VolumeListing:
        if volume_id == damaged.id:
            raise ObjectStorageError("Object storage returned InternalError")
        return await list_files(bucket, volume_id, *page)

    monkeypatch.setattr(platform.volume_storage, "list", refuse)

    broken = await platform.check()

    assert [line.partition(": ")[0] for line in broken] == [
        "project sales, table lab.shop_raw.orders",
        "project sales, volume lab.shop_raw.scans",
    ]


async def test_a_catalog_that_cannot_be_reached_is_named_and_the_others_are_checked(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    platform.add_table("orders")
    for catalog in (platform.prod, platform.hr_lab):
        platform.lose(platform.add_table("orders", catalog=catalog) + "/data/0.parquet")
    list_objects = platform.catalog_server.list_objects

    async def refuse(catalog_id: UUID) -> dict[str, tuple[Namespace, str | None]]:
        if catalog_id == platform.lab.id:
            raise CatalogServerError("Lakekeeper returned 500: no such secret")
        return await list_objects(catalog_id)

    monkeypatch.setattr(platform.catalog_server, "list_objects", refuse)

    broken = await platform.check()

    assert [line.partition(" file ")[0] for line in broken] == [
        "project hr, table lab.shop_raw.orders: data",
        "project sales, catalog lab: Lakekeeper returned 500: no such secret, "
        "its tables and views not checked",
        "project sales, table prod.shop_raw.orders: data",
    ]


@pytest.mark.parametrize("gone", ["object_storage", "catalog_server"])
async def test_what_does_not_answer_is_named_once_a_catalog(platform: Platform, gone: str) -> None:
    for name in ("customers", "orders"):
        platform.add_table(name)
    getattr(platform, gone).fail = True

    broken = await platform.check()

    assert [line.partition(": ")[0] for line in broken] == {
        # The catalogs without tables ask the storage for nothing.
        "object_storage": ["project sales, catalog lab"],
        "catalog_server": [
            "project hr, catalog lab",
            "project sales, catalog lab",
            "project sales, catalog prod",
        ],
    }[gone]
    if gone == "object_storage":
        assert broken[0].endswith("unreachable, 2 of its tables and views not checked")


async def test_tables_are_checked_in_batches_and_it_says_how_far_it_is(
    platform: Platform, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(restore_check, "BATCH", 2)
    monkeypatch.setattr(restore_check, "FILES", 2)
    for number in range(5):
        folder = platform.add_table(f"t{number}", data=[f"{i}.parquet" for i in range(7)])
    platform.lose(f"{folder}/data/6.parquet")

    (broken,) = await platform.check()

    assert broken.startswith("project sales, table lab.shop_raw.t4: data file")
    assert [line.strip() for line in platform.told[:-1]] == [
        f"sales, lab: {done} of 5 tables and views" for done in (2, 4, 5)
    ]
