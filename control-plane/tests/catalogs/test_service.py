import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.catalogs.models import CatalogStatus
from control_plane.catalogs.schemas import CatalogCreate, CatalogUpdate
from control_plane.catalogs.service import CatalogService
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ports import CatalogNotEmptyError, CatalogServerError
from control_plane.projects.schemas import ProjectCreate
from control_plane.projects.service import ProjectService
from tests.conftest import (
    FakeCatalogServer,
    FakeObjectStorage,
    FakeRunOutputStorage,
    make_table,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
def service(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    run_outputs: FakeRunOutputStorage,
    principal: Principal,
) -> CatalogService:
    return CatalogService(session, catalog_server, object_storage, run_outputs, principal)


@pytest.fixture
def projects(
    session: AsyncSession, catalog_server: FakeCatalogServer, principal: Principal
) -> ProjectService:
    return ProjectService(session, catalog_server, principal)


@pytest.fixture(autouse=True)
async def sales(projects: ProjectService) -> str:
    """The id of project Sales."""
    return (await projects.create(ProjectCreate(display_name="Sales"))).short_id


def new_catalog() -> CatalogCreate:
    return CatalogCreate(sql_name="prod", display_name="Production")


async def test_create_provisions_bucket_and_catalog(
    sales: str,
    service: CatalogService,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
) -> None:
    catalog = await service.create(sales, new_catalog())

    assert catalog.status == CatalogStatus.ACTIVE
    assert catalog.bucket == f"ternakdata-{catalog.id}"
    assert object_storage.buckets == {catalog.bucket}
    assert catalog_server.catalogs == {catalog.id: catalog.bucket}


async def test_create_grants_the_catalog_to_its_reader_and_writer(
    sales: str, service: CatalogService, catalog_server: FakeCatalogServer
) -> None:
    catalog = await service.create(sales, new_catalog())

    assert catalog_server.grants == {
        catalog.id: (f"catalog:{catalog.id}:reader", f"catalog:{catalog.id}:writer")
    }


async def test_create_marks_failed_when_grants_fail(
    sales: str,
    service: CatalogService,
    catalog_server: FakeCatalogServer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(*args: object, **kwargs: object) -> None:
        raise CatalogServerError("Lakekeeper returned 500: grants")

    monkeypatch.setattr(catalog_server, "grant_catalog", refuse)

    catalog = await service.create(sales, new_catalog())

    assert catalog.status == CatalogStatus.FAILED
    assert catalog.status_message == "Lakekeeper returned 500: grants"


async def test_create_marks_failed_when_storage_is_down(
    sales: str, service: CatalogService, object_storage: FakeObjectStorage
) -> None:
    object_storage.fail = True

    catalog = await service.create(sales, new_catalog())

    assert catalog.status == CatalogStatus.FAILED
    assert catalog.status_message == "Object storage is unreachable"


async def test_retry_after_failure_activates(
    sales: str, service: CatalogService, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    await service.create(sales, new_catalog())
    catalog_server.fail = False

    catalog = await service.retry(sales, "prod")

    assert catalog.status == CatalogStatus.ACTIVE
    assert catalog.status_message is None


async def test_name_in_sql_is_unique_per_project_only(
    sales: str, service: CatalogService, projects: ProjectService
) -> None:
    finance = await projects.create(ProjectCreate(display_name="Finance"))
    await service.create(sales, new_catalog())

    await service.create(finance.short_id, new_catalog())  # same names, other project: fine
    with pytest.raises(ConflictError):
        await service.create(sales, new_catalog())


async def test_create_needs_an_active_project(
    service: CatalogService, projects: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    finance = await projects.create(ProjectCreate(display_name="Finance"))
    catalog_server.fail = False

    with pytest.raises(ConflictError):
        await service.create(finance.short_id, new_catalog())


async def test_unknown_project_is_not_found(service: CatalogService) -> None:
    with pytest.raises(NotFoundError):
        await service.list("missing")


async def test_update_changes_only_what_is_given(sales: str, service: CatalogService) -> None:
    await service.create(sales, CatalogCreate(sql_name="prod", display_name="P", description="Old"))

    renamed = await service.update(sales, "prod", CatalogUpdate(display_name="Prod"))
    assert (renamed.sql_name, renamed.display_name, renamed.description) == ("prod", "Prod", "Old")

    described = await service.update(sales, "prod", CatalogUpdate(description=" Orders "))
    assert (described.display_name, described.description) == ("Prod", "Orders")


async def test_delete_removes_catalog_and_bucket(
    sales: str,
    service: CatalogService,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
) -> None:
    await service.create(sales, new_catalog())

    with pytest.raises(InvalidRequestError):
        await service.delete(sales, "prod", confirm_sql_name="wrong")
    await service.delete(sales, "prod", confirm_sql_name="prod")

    assert catalog_server.catalogs == {}
    assert catalog_server.grants == {}
    assert object_storage.buckets == set()
    with pytest.raises(NotFoundError):
        await service.get(sales, "prod")


async def test_delete_refuses_a_catalog_with_tables(
    sales: str,
    service: CatalogService,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
) -> None:
    catalog = await service.create(sales, new_catalog())
    catalog_server.non_empty.add(catalog.id)

    with pytest.raises(CatalogNotEmptyError):
        await service.delete(sales, "prod", confirm_sql_name="prod")

    assert object_storage.buckets == {catalog.bucket}  # no data removed
    assert (await service.get(sales, "prod")).status == CatalogStatus.ACTIVE


async def test_project_with_catalogs_cannot_be_deleted(
    sales: str, service: CatalogService, projects: ProjectService
) -> None:
    await service.create(sales, new_catalog())

    with pytest.raises(ConflictError):
        await projects.delete(sales, confirm_name="Sales")


async def test_lists_namespaces_and_tables(
    sales: str, service: CatalogService, catalog_server: FakeCatalogServer
) -> None:
    catalog = await service.create(sales, new_catalog())
    catalog_server.add_table(catalog.id, make_table(("bronze",), "orders"))
    catalog_server.add_namespace(catalog.id, ("silver", "daily"))

    assert await service.list_namespaces(sales, "prod") == [("bronze",), ("silver",)]
    assert await service.list_namespaces(sales, "prod", ("silver",)) == [("silver", "daily")]
    assert await service.list_tables(sales, "prod", ("bronze",)) == ["orders"]
    table = await service.describe_table(sales, "prod", ("bronze",), "orders")
    assert table.partitioning == ["day(created_at)"]


async def test_missing_namespace_is_not_found(sales: str, service: CatalogService) -> None:
    await service.create(sales, new_catalog())

    with pytest.raises(NotFoundError):
        await service.list_tables(sales, "prod", ("missing",))


async def test_contents_need_an_active_catalog(
    sales: str, service: CatalogService, object_storage: FakeObjectStorage
) -> None:
    object_storage.fail = True
    await service.create(sales, new_catalog())  # provisioning fails: status "failed"

    with pytest.raises(ConflictError, match="not active"):
        await service.list_namespaces(sales, "prod")
