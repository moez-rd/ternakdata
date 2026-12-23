import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.grants.applier import AccessApplier
from control_plane.members.schemas import MemberAdd
from control_plane.ports import CatalogServerError
from control_plane.projects.models import ProjectStatus
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.projects.service import ProjectService
from control_plane.runtime import Runtime
from tests.conftest import FakeCatalogServer, FakeRunOutputStorage

pytestmark = pytest.mark.anyio


@pytest.fixture
def service(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    applier: AccessApplier,
    principal: Principal,
) -> ProjectService:
    return ProjectService(session, catalog_server, FakeRunOutputStorage(), applier, principal)


def new_project() -> ProjectCreate:
    return ProjectCreate(display_name="Sales")


async def test_create_provisions_catalog_server_project(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    project = await service.create(new_project())

    assert project.status == ProjectStatus.ACTIVE
    assert project.catalog_server_project_id == str(project.id)
    assert catalog_server.projects == {project.id: project.short_id}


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
    created = await service.create(new_project())
    catalog_server.fail = False

    project = await service.retry(created.short_id)

    assert project.status == ProjectStatus.ACTIVE
    assert project.status_message is None


async def test_retry_rejects_active_project(service: ProjectService) -> None:
    created = await service.create(new_project())

    with pytest.raises(ConflictError):
        await service.retry(created.short_id)


async def test_duplicate_name_is_a_conflict(service: ProjectService) -> None:
    await service.create(new_project())

    with pytest.raises(ConflictError):
        await service.create(new_project())


async def test_rename_changes_display_name_only(service: ProjectService) -> None:
    created = await service.create(new_project())

    project = await service.rename(created.short_id, ProjectUpdate(display_name="Sales Team"))

    assert (project.id, project.display_name) == (created.id, "Sales Team")


async def test_delete_requires_matching_confirmation(service: ProjectService) -> None:
    created = await service.create(new_project())

    with pytest.raises(InvalidRequestError):
        await service.delete(created.short_id, confirm_name="wrong")


async def test_delete_removes_project_and_catalog_server_project(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    created = await service.create(new_project())

    await service.delete(created.short_id, confirm_name="Sales")

    assert catalog_server.projects == {}
    with pytest.raises(NotFoundError):
        await service.get(created.short_id)


async def test_delete_leaves_no_subject_behind(
    service: ProjectService,
    runtime: Runtime,
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    principal: Principal,
) -> None:
    created = await service.create(new_project())
    members = runtime.members(session, principal)
    member = await members.add(created.short_id, MemberAdd(email="max@example.com"))
    # Leaving waits when the project goes, and goes with it.
    catalog_server.fail = True
    await members.remove(created.short_id, member.user_id)
    catalog_server.fail = False
    assert any(str(member.user_id) in subject for subject in catalog_server.subjects)

    await service.delete(created.short_id, confirm_name="Sales")

    assert catalog_server.subjects == set()


async def test_delete_keeps_project_when_catalog_server_fails(
    service: ProjectService, catalog_server: FakeCatalogServer
) -> None:
    created = await service.create(new_project())
    catalog_server.fail = True

    with pytest.raises(CatalogServerError):
        await service.delete(created.short_id, confirm_name="Sales")

    assert (await service.get(created.short_id)).status == ProjectStatus.ACTIVE
