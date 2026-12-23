"""What grants let people do with volumes, their files and namespaces."""

from collections.abc import AsyncIterator, Awaitable, Callable

import pytest

from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.service import CatalogService
from control_plane.errors import ForbiddenError, NotFoundError
from control_plane.grants.models import Grant
from control_plane.grants.schemas import GrantGive
from control_plane.volumes.schemas import UploadCreate, VolumeCreate, VolumeUpdate
from control_plane.volumes.service import VolumeService
from tests.catalogs.test_visibility import Viewers, viewers
from tests.conftest import FakeVolumeStorage

__all__ = ["viewers"]

pytestmark = pytest.mark.anyio

FILES = ("ops", "files")


class Volumes:
    """The volumes lab.ops.files, lab.raw.files and hr.pay.files, as Max finds them."""

    def __init__(self, viewers: Viewers) -> None:
        self.viewers = viewers
        self.project = viewers.project
        self.owner = self.service("olivia")
        self.max = self.service("max")

    def service(self, name: str) -> VolumeService:
        return self.viewers.runtime.volumes(self.viewers.session, self.viewers.who[name])

    @property
    def catalogs(self) -> CatalogService:
        return self.viewers.catalogs(self.viewers.who["max"])

    async def give(
        self, access: str, catalog: str, namespace: str | None = None, volume: str | None = None
    ) -> Grant:
        on = {
            "catalog": catalog,
            "namespace": namespace and [namespace],
            "volume": volume,
        }
        request = {"receiver": self.viewers.receivers["max"], "object": on, "access": access}
        grants = self.viewers.runtime.grants(self.viewers.session, LOCAL_PRINCIPAL)
        return await grants.give(self.project, GrantGive.model_validate(request))

    async def listed(self, catalog: str = "lab") -> dict[str, tuple[bool, bool]]:
        """What Max sees, with whether he may write and manage it."""
        return {
            f"{seen.volume.namespace}.{seen.volume.name}": (seen.may_write, seen.may_manage)
            for seen in await self.max.list(self.project, catalog)
        }


@pytest.fixture
async def volumes(viewers: Viewers, volume_storage: FakeVolumeStorage) -> Volumes:
    volumes = Volumes(viewers)
    for catalog, namespace in (("lab", "ops"), ("lab", "raw"), ("hr", "pay")):
        made = await volumes.owner.create(
            volumes.project, catalog, VolumeCreate(namespace=namespace, name="files")
        )
        for path in ("a.csv", "old/b.csv"):
            await volume_storage.write(made.volume.catalog.bucket, made.volume.id, path, b"a")
    return volumes


async def refused(error: type[Exception], *calls: Callable[[], Awaitable[object]]) -> None:
    for call in calls:
        with pytest.raises(error):
            await call()


def reading(volumes: Volumes) -> list[Callable[[], Awaitable[object]]]:
    max_, at = volumes.max, (volumes.project, "lab", *FILES)
    return [
        lambda: max_.get(*at),
        lambda: max_.list_folder(*at, "", None, 10),
        lambda: max_.head(*at, "a.csv"),
        lambda: max_.download(*at, "a.csv", None),
    ]


def writing(volumes: Volumes) -> list[Callable[[], Awaitable[object]]]:
    max_, at = volumes.max, (volumes.project, "lab", *FILES)
    return [
        lambda: max_.start_upload(*at, UploadCreate(path="c.csv", size=1)),
        lambda: max_.delete_file(*at, "a.csv"),
        lambda: max_.delete_folder(*at, "old"),
    ]


def managing(volumes: Volumes) -> list[Callable[[], Awaitable[object]]]:
    max_, at = volumes.max, (volumes.project, "lab", *FILES)
    return [
        lambda: max_.create(at[0], "lab", VolumeCreate(namespace="ops", name="more")),
        lambda: max_.rename(*at, VolumeUpdate(name="inbox")),
        lambda: max_.delete(at[0], "lab", "ops", "inbox", "inbox"),
    ]


async def test_a_hidden_volume_is_not_found(volumes: Volumes) -> None:
    await volumes.give("write", "lab", "raw", "files")

    assert await volumes.listed() == {"raw.files": (True, False)}
    await refused(NotFoundError, *reading(volumes), *writing(volumes), *managing(volumes)[1:])
    # Whether the namespace exists is not told.
    for namespace in ("ops", "nothing"):
        with pytest.raises(ForbiddenError, match=f"may write namespace 'lab.{namespace}'"):
            await volumes.max.create(
                volumes.project, "lab", VolumeCreate(namespace=namespace, name="more")
            )
    for name in ("files", "nothing"):
        with pytest.raises(NotFoundError, match=f"^Volume 'lab.ops.{name}' not found$"):
            await volumes.max.get(volumes.project, "lab", "ops", name)


@pytest.mark.parametrize("on", [("lab",), ("lab", "ops"), ("lab", *FILES)])
async def test_read_lists_and_downloads(volumes: Volumes, on: tuple[str, ...]) -> None:
    await volumes.give("read", *on)

    assert (await volumes.listed())["ops.files"] == (False, False)
    for call in reading(volumes):
        await call()
    await refused(ForbiddenError, *writing(volumes), *managing(volumes)[:2])


@pytest.mark.parametrize("on", [("lab",), ("lab", "ops"), ("lab", *FILES)])
async def test_write_changes_files_and_on_the_namespace_volumes(
    volumes: Volumes, on: tuple[str, ...]
) -> None:
    await volumes.give("write", *on)
    on_volume = len(on) == 3

    assert (await volumes.listed())["ops.files"] == (True, not on_volume)
    for call in (*reading(volumes), *writing(volumes)):
        await call()
    if on_volume:
        await refused(ForbiddenError, *managing(volumes)[:2])
    else:
        for call in managing(volumes):
            await call()
        assert "ops.more" in await volumes.listed()


async def test_a_grant_on_a_volume_shows_what_it_is_in_and_no_more(volumes: Volumes) -> None:
    await volumes.give("read", "lab", *FILES)

    # The namespaces in ops, and the tables beside the volume, stay hidden.
    assert await volumes.viewers.seen("max") == {"lab", "lab.ops"}
    assert await volumes.viewers.seen_in_mcp("max") == {"lab", "lab.ops"}
    assert set(await volumes.listed()) == {"ops.files"}


async def test_a_grant_on_a_table_shows_no_volume_beside_it(volumes: Volumes) -> None:
    await volumes.viewers.give("max", "lab", "ops", table="orders")

    assert await volumes.listed() == {}


async def test_an_upload_stops_when_its_owner_loses_write(volumes: Volumes) -> None:
    async def part() -> AsyncIterator[bytes]:
        yield b"abc"

    max_, at = volumes.max, (volumes.project, "lab", *FILES)
    await volumes.give("write", "lab", *FILES)
    _, _, upload = await max_.start_upload(*at, UploadCreate(path="c.csv", size=3))
    upload_id = upload.id
    await max_.send_part(*at, upload_id, 1, 3, part())

    await volumes.give("read", "lab", *FILES)

    await refused(
        ForbiddenError,
        lambda: max_.send_part(*at, upload_id, 1, 3, part()),
        lambda: max_.complete_upload(*at, upload_id),
    )
    listing = (await max_.list_folder(*at, "", None, 10))[2]
    assert [entry.path for entry in listing.entries] == ["a.csv", "old/"]
    # They may still drop what they sent.
    await max_.abort_upload(*at, upload_id)


async def test_write_on_a_catalog_creates_and_deletes_namespaces(volumes: Volumes) -> None:
    catalogs, project = volumes.catalogs, volumes.project
    await volumes.give("read", "lab")
    await refused(
        ForbiddenError,
        lambda: catalogs.create_namespace(project, "lab", ("new",)),
        lambda: catalogs.delete_namespace(project, "lab", ("raw",)),
    )

    await volumes.give("write", "lab")

    await catalogs.create_namespace(project, "lab", ("new",))
    await catalogs.delete_namespace(project, "lab", ("new",))
    await volumes.max.create(project, "lab", VolumeCreate(namespace="made", name="files"))
    # Not the catalog itself, nor another one.
    await refused(ForbiddenError, lambda: catalogs.delete(project, "lab", "lab"))
    await refused(NotFoundError, lambda: catalogs.create_namespace(project, "hr", ("new",)))


async def test_write_on_a_namespace_creates_and_deletes_those_in_it(volumes: Volumes) -> None:
    catalogs, project = volumes.catalogs, volumes.project
    await volumes.give("write", "lab", "ops")

    await catalogs.create_namespace(project, "lab", ("ops", "new"))
    await catalogs.delete_namespace(project, "lab", ("ops", "new"))

    await refused(
        ForbiddenError,
        lambda: catalogs.create_namespace(project, "lab", ("new",)),
        lambda: catalogs.delete_namespace(project, "lab", ("ops",)),
    )
    # As if it did not exist.
    await refused(
        NotFoundError,
        lambda: catalogs.delete_namespace(project, "lab", ("raw",)),
        lambda: catalogs.create_namespace(project, "lab", ("raw", "new")),
    )


async def test_a_catalog_tells_what_the_caller_may_write(volumes: Volumes) -> None:
    await volumes.give("write", "lab", "ops")
    await volumes.give("write", "lab", "raw", "files")
    await volumes.give("write", "hr")
    catalogs = volumes.catalogs

    listed = await catalogs.list(volumes.project)
    writable = await catalogs.writable(listed)

    assert {
        catalog.sql_name: (writable[catalog.id].every, writable[catalog.id].namespaces)
        for catalog in listed
    } == {"hr": (True, frozenset()), "lab": (False, frozenset({("ops",)}))}
