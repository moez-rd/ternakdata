import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.ports import CatalogServerError
from control_plane.projects.models import ProjectStatus
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.projects.service import ProjectService
from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio


@pytest.fixture
def service(
    session: AsyncSession, catalog_server: FakeCatalogServer, principal: Principal
) -> ProjectService:
    return ProjectService(session, catalog_server, principal)


def new_project(slug: str = "sales") -> ProjectCreate:
    return ProjectCreate(slug=slug, display_name="Sales")


async def test_create_provisions_catalog_server_project(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    project = await service.create(new_project())

    assert project.status == ProjectStatus.ACTIVE
    assert project.catalog_server_project_id == str(project.id)
    assert catalog_server.projects == {project.id: "sales"}


async def test_create_marks_failed_when_catalog_server_is_down(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True

    project = await service.create(new_project())

    assert project.status == ProjectStatus.FAILED
    assert project.status_message == "Catalog server is unreachable"
    assert project.catalog_server_project_id is None


async def test_retry_after_failure_activates(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    await service.create(new_project())
    catalog_server.fail = False

    project = await service.retry("sales")

    assert project.status == ProjectStatus.ACTIVE
    assert project.status_message is None


async def test_retry_rejects_active_project(service: ProjectService) -> None:
    await service.create(new_project())

    with pytest.raises(ConflictError):
        await service.retry("sales")


async def test_duplicate_slug_is_a_conflict(service: ProjectService) -> None:
    await service.create(new_project())

    with pytest.raises(ConflictError):
        await service.create(new_project())


async def test_rename_changes_display_name_only(service: ProjectService) -> None:
    await service.create(new_project())

    project = await service.rename("sales", ProjectUpdate(display_name="Sales Team"))

    assert (project.slug, project.display_name) == ("sales", "Sales Team")


async def test_delete_requires_matching_confirmation(service: ProjectService) -> None:
    await service.create(new_project())

    with pytest.raises(InvalidRequestError):
        await service.delete("sales", confirm_slug="wrong")


async def test_delete_removes_project_and_catalog_server_project(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    await service.create(new_project())

    await service.delete("sales", confirm_slug="sales")

    assert catalog_server.projects == {}
    with pytest.raises(NotFoundError):
        await service.get("sales")


async def test_delete_keeps_project_when_catalog_server_fails(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    await service.create(new_project())
    catalog_server.fail = True

    with pytest.raises(CatalogServerError):
        await service.delete("sales", confirm_slug="sales")

    assert (await service.get("sales")).status == ProjectStatus.ACTIVE
