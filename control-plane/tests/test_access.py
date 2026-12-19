"""The access rules (control_plane.access), as every service applies them."""

from collections.abc import AsyncIterator
from typing import Any

import pytest
from pydantic import TypeAdapter
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL, Identity, Principal
from control_plane.catalogs.schemas import CatalogCreate, CatalogUpdate
from control_plane.catalogs.service import CatalogService
from control_plane.connections.schemas import ConnectionCreate, ConnectionUpdate
from control_plane.connections.service import ConnectionService
from control_plane.errors import ConflictError, ForbiddenError, NotFoundError
from control_plane.ingestions.schemas import IngestionCreate, IngestionUpdate
from control_plane.ingestions.service import IngestionService
from control_plane.jobs.schemas import JobCreate, JobUpdate
from control_plane.jobs.service import JobService
from control_plane.members.models import ProjectRole
from control_plane.members.schemas import MemberAdd, MemberUpdate
from control_plane.members.service import MemberService
from control_plane.ports import CatalogServerError
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.models import RunStatus
from control_plane.runs.schemas import RunRead, RunStarter
from control_plane.runs.service import RunService
from control_plane.runtime import Runtime
from control_plane.sharing.objects.query_endpoint import EndpointCreate, EndpointUpdate
from control_plane.sharing.schemas import ConsumerAdd, ShareCreate, ShareUpdate
from control_plane.sharing.service import SharingService
from control_plane.targets.models import TargetKind
from control_plane.targets.schemas import TargetRef
from control_plane.transformations.code_sources.registry import code_settings
from control_plane.transformations.schemas import TransformationCreate, TransformationUpdate
from control_plane.transformations.service import TransformationService
from control_plane.users.admission import admit, principal_of
from control_plane.users.models import User
from control_plane.users.schemas import UserCreate, UserUpdate
from control_plane.users.service import UserService
from control_plane.volumes.schemas import UploadCreate, VolumeCreate, VolumeUpdate
from control_plane.volumes.service import VolumeService
from control_plane.workspaces.schemas import (
    WorkspaceFileCreate,
    WorkspaceFileSave,
)
from control_plane.workspaces.service import WorkspaceService
from tests.conftest import (
    FakeCatalogServer,
    FakePostgresProbe,
    FakeQueryEngine,
    FakeVolumeStorage,
)

pytestmark = pytest.mark.anyio

ISSUER = "https://idp.test"


def identity(name: str, *, email: str | None = None, verified: bool = True) -> Identity:
    return Identity(
        issuer=ISSUER,
        subject=f"sub-{name}",
        username=name,
        display_name=name.title(),
        email=email if email is not None else f"{name}@example.com",
        email_verified=verified,
        groups=(),
    )


class Actors:
    """Project sales with catalog prod: Olivia owns it, Max is a member, Nina is not in it."""

    def __init__(
        self,
        session: AsyncSession,
        runtime: Runtime,
        catalog_server: FakeCatalogServer,
        volume_storage: FakeVolumeStorage,
        query_engine: FakeQueryEngine,
        postgres_probe: FakePostgresProbe,
    ) -> None:
        self.session = session
        self.runtime = runtime
        self.catalog_server = catalog_server
        self.volume_storage = volume_storage
        self.query_engine = query_engine
        self.postgres_probe = postgres_probe
        self.users: dict[str, Principal] = {}

    async def setup(self) -> None:
        admin = LOCAL_PRINCIPAL
        await self.projects(admin).create(ProjectCreate(slug="sales", display_name="Sales"))
        await self.projects(admin).create(ProjectCreate(slug="finance", display_name="Finance"))
        await self.catalogs(admin).create("sales", CatalogCreate(slug="prod", display_name="P"))
        members = self.members(admin)
        await members.add("sales", MemberAdd(email="olivia@example.com", role=ProjectRole.OWNER))
        await members.add("sales", MemberAdd(email="max@example.com"))
        await self.users_of(admin).create(UserCreate(email="nina@example.com"))
        for name in ("olivia", "max", "nina"):
            user = await admit(self.session, identity(name), frozenset())
            assert user is not None
            self.users[name] = principal_of(user, ())

    def projects(self, principal: Principal) -> ProjectService:
        return self.runtime.projects(self.session, principal)

    def catalogs(self, principal: Principal) -> CatalogService:
        return self.runtime.catalogs(self.session, principal)

    def volumes(self, principal: Principal) -> VolumeService:
        return self.runtime.volumes(self.session, principal)

    def users_of(self, principal: Principal) -> UserService:
        return self.runtime.users(self.session, principal)

    def queries(self, principal: Principal) -> QueryService:
        return self.runtime.queries(self.session, principal)

    def connections(self, principal: Principal) -> ConnectionService:
        return self.runtime.connections(self.session, principal)

    def ingestions(self, principal: Principal) -> IngestionService:
        return self.runtime.ingestions(self.session, principal)

    def transformations(self, principal: Principal) -> TransformationService:
        return self.runtime.transformations(self.session, principal)

    def jobs(self, principal: Principal) -> JobService:
        return self.runtime.jobs(self.session, principal)

    def runs(self, principal: Principal) -> RunService:
        return self.runtime.runs(self.session, principal)

    def workspaces(self, principal: Principal) -> WorkspaceService:
        return self.runtime.workspaces(self.session, principal)

    def members(self, principal: Principal) -> MemberService:
        return self.runtime.members(self.session, principal)

    def sharing(self, principal: Principal) -> SharingService:
        return self.runtime.sharing(self.session, principal)


@pytest.fixture
async def actors(
    session: AsyncSession,
    runtime: Runtime,
    catalog_server: FakeCatalogServer,
    volume_storage: FakeVolumeStorage,
    query_engine: FakeQueryEngine,
    postgres_probe: FakePostgresProbe,
) -> Actors:
    actors = Actors(session, runtime, catalog_server, volume_storage, query_engine, postgres_probe)
    await actors.setup()
    return actors


# --- Projects ---------------------------------------------------------------------------


async def test_people_see_only_their_projects(actors: Actors) -> None:
    for name in ("olivia", "max"):
        assert [p.slug for p in await actors.projects(actors.users[name]).list()] == ["sales"]
    assert await actors.projects(actors.users["nina"]).list() == []
    assert len(await actors.projects(LOCAL_PRINCIPAL).list()) == 2


async def test_other_projects_do_not_exist_for_them(actors: Actors) -> None:
    nina = actors.users["nina"]

    with pytest.raises(NotFoundError, match="Project 'sales' not found"):
        await actors.projects(nina).get("sales")
    with pytest.raises(NotFoundError):
        await actors.catalogs(nina).list("sales")


async def test_only_platform_admins_create_and_delete_projects(actors: Actors) -> None:
    olivia = actors.users["olivia"]

    with pytest.raises(ForbiddenError):
        await actors.projects(olivia).create(ProjectCreate(slug="mine", display_name="Mine"))
    with pytest.raises(ForbiddenError):
        await actors.projects(olivia).delete("sales", confirm_slug="sales")


async def test_only_owners_rename_a_project(actors: Actors) -> None:
    update = ProjectUpdate(display_name="Sales Team")

    with pytest.raises(ForbiddenError):
        await actors.projects(actors.users["max"]).rename("sales", update)
    renamed = await actors.projects(actors.users["olivia"]).rename("sales", update)

    assert renamed.display_name == "Sales Team"


# --- Catalogs ---------------------------------------------------------------------------


async def test_members_work_with_catalogs(actors: Actors) -> None:
    catalogs = actors.catalogs(actors.users["max"])

    assert [c.slug for c in await catalogs.list("sales")] == ["prod"]
    assert await catalogs.list_namespaces("sales", "prod") == []


async def test_owners_manage_volumes_and_members_work_with_their_files(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    landing = VolumeCreate(namespace="shop_raw", name="landing")

    with pytest.raises(ForbiddenError):
        await actors.volumes(max_).create("sales", "prod", landing)
    catalog, volume = await actors.volumes(olivia).create("sales", "prod", landing)
    await actors.volume_storage.write(catalog.bucket, volume.id, "raw/a.csv", b"a")

    files = actors.volumes(max_)
    assert [v.name for v in (await files.list("sales", "prod"))[1]] == ["landing"]
    listing = (await files.list_folder("sales", "prod", "shop_raw", "landing", "raw", None, 10))[2]
    assert [e.path for e in listing.entries] == ["raw/a.csv"]
    await files.delete_file("sales", "prod", "shop_raw", "landing", "raw/a.csv")
    with pytest.raises(ForbiddenError):
        await files.rename("sales", "prod", "shop_raw", "landing", VolumeUpdate(name="inbox"))
    with pytest.raises(ForbiddenError):
        await files.delete("sales", "prod", "shop_raw", "landing", "landing")

    for call in [
        actors.volumes(nina).list("sales", "prod"),
        actors.volumes(nina).list_folder("sales", "prod", "shop_raw", "landing", "", None, 10),
    ]:
        with pytest.raises(NotFoundError):
            await call


async def test_an_upload_is_its_starters_alone(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    volume = ("sales", "prod", "shop_raw", "landing")
    await actors.volumes(olivia).create(
        "sales", "prod", VolumeCreate(namespace="shop_raw", name="landing")
    )
    upload = (
        await actors.volumes(olivia).start_upload(*volume, UploadCreate(path="a.csv", size=3))
    )[2].id

    async def part() -> AsyncIterator[bytes]:
        yield b"abc"

    hijacker = actors.volumes(max_)
    for call in [
        hijacker.get_upload(*volume, upload),
        hijacker.send_part(*volume, upload, 1, 3, part()),
        hijacker.complete_upload(*volume, upload),
        hijacker.abort_upload(*volume, upload),
    ]:
        with pytest.raises(NotFoundError):
            await call

    await actors.volumes(olivia).send_part(*volume, upload, 1, 3, part())
    await actors.volumes(olivia).complete_upload(*volume, upload)
    assert actors.volume_storage.keys()[0].endswith("/a.csv")


# --- Workspaces -------------------------------------------------------------------------


async def test_each_member_gets_a_private_workspace_no_one_else_sees(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    [own, shared] = await actors.workspaces(max_).list("sales")
    assert own.user_id == max_.user_id and shared.user_id is None
    await actors.workspaces(max_).create_file("sales", own.id, WorkspaceFileCreate(path="a.sql"))

    # Not even owners or platform admins: a private workspace is its member's alone.
    for other in (olivia, LOCAL_PRINCIPAL):
        assert own.id not in [w.id for w in await actors.workspaces(other).list("sales")]
        workspaces = actors.workspaces(other)
        for call in (
            workspaces.get("sales", own.id),
            workspaces.list_folder("sales", own.id, ""),
            workspaces.read("sales", own.id, "a.sql"),
            workspaces.create_file("sales", own.id, WorkspaceFileCreate(path="b.sql")),
            workspaces.save("sales", own.id, "a.sql", WorkspaceFileSave(content="x", revision=1)),
            workspaces.delete_file("sales", own.id, "a.sql", None),
        ):
            with pytest.raises(NotFoundError):
                await call
    with pytest.raises(NotFoundError):
        await actors.workspaces(nina).list("sales")


async def test_a_private_workspace_goes_when_its_member_leaves(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    [own, shared] = await actors.workspaces(max_).list("sales")
    await actors.workspaces(max_).create_file("sales", own.id, WorkspaceFileCreate(path="a.sql"))

    await actors.members(actors.users["olivia"]).remove("sales", max_.user_id)
    await actors.members(actors.users["olivia"]).add("sales", MemberAdd(email="max@example.com"))

    [again, still_shared] = await actors.workspaces(max_).list("sales")
    assert again.id != own.id and still_shared.id == shared.id
    assert await actors.workspaces(max_).list_folder("sales", again.id, "") == []


async def test_every_member_reads_and_writes_the_projects_shared_workspace(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    [_, shared] = await actors.workspaces(max_).list("sales")
    [_, olivia_shared] = await actors.workspaces(olivia).list("sales")
    assert shared.id == olivia_shared.id

    files = actors.workspaces(max_)
    file, _ = await files.create_file(
        "sales", shared.id, WorkspaceFileCreate(path="q.sql", content="1")
    )
    assert file.editor is not None and file.editor.display_name == "Max"
    await files.save(
        "sales", shared.id, "q.sql", WorkspaceFileSave(content="2", revision=file.revision)
    )
    _, content = await actors.workspaces(olivia).read("sales", shared.id, "q.sql")
    assert content == b"2"
    assert [w.user_id for w in await actors.workspaces(LOCAL_PRINCIPAL).list("sales")] == [None]
    with pytest.raises(NotFoundError):
        await actors.workspaces(nina).read("sales", shared.id, "q.sql")


async def test_members_query_their_projects_only(actors: Actors) -> None:
    sql = "SELECT * FROM prod.bronze.orders"

    await actors.queries(actors.users["max"]).run("sales", sql, 10)
    with pytest.raises(NotFoundError):
        await actors.queries(actors.users["nina"]).run("sales", sql, 10)

    assert len(actors.query_engine.runs) == 1


async def test_only_owners_manage_catalogs(actors: Actors) -> None:
    max_ = actors.catalogs(actors.users["max"])
    olivia = actors.catalogs(actors.users["olivia"])
    new = CatalogCreate(slug="dev", display_name="Dev")

    with pytest.raises(ForbiddenError):
        await max_.create("sales", new)
    with pytest.raises(ForbiddenError):
        await max_.update("sales", "prod", CatalogUpdate(display_name="Production"))
    with pytest.raises(ForbiddenError):
        await max_.delete("sales", "prod", confirm_slug="prod")
    with pytest.raises(ForbiddenError):
        await max_.create_namespace("sales", "prod", ("bronze",))
    await olivia.create_namespace("sales", "prod", ("bronze",))
    with pytest.raises(ForbiddenError):
        await max_.delete_namespace("sales", "prod", ("bronze",))
    assert (await olivia.create("sales", new)).slug == "dev"


# --- Connections ------------------------------------------------------------------------

SHOP: ConnectionCreate = TypeAdapter(ConnectionCreate).validate_python(
    {
        "slug": "shop",
        "kind": "postgres",
        "display_name": "Shop",
        "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
        "secret": "s3cret",
    }
)


async def test_only_owners_manage_connections(actors: Actors) -> None:
    max_ = actors.connections(actors.users["max"])
    olivia = actors.connections(actors.users["olivia"])

    with pytest.raises(ForbiddenError):
        await max_.create("sales", SHOP)
    await olivia.create("sales", SHOP)
    with pytest.raises(ForbiddenError):
        await max_.update("sales", "shop", ConnectionUpdate(display_name="Shop DB"))
    with pytest.raises(ForbiddenError):
        await max_.delete("sales", "shop")


async def test_members_see_connections_but_cannot_use_them(actors: Actors) -> None:
    await actors.connections(actors.users["olivia"]).create("sales", SHOP)
    max_ = actors.connections(actors.users["max"])

    assert [c.slug for c in await max_.list("sales")] == ["shop"]
    with pytest.raises(ForbiddenError):
        await max_.test("sales", "shop")
    with pytest.raises(ForbiddenError):
        await max_.list_objects("sales", "shop", "public")
    with pytest.raises(NotFoundError):
        await actors.connections(actors.users["nina"]).list("sales")
    assert actors.postgres_probe.logins == []


# --- Ingestions --------------------------------------------------------------------------

SHOP_INGESTION = IngestionCreate.model_validate(
    {
        "slug": "shop",
        "display_name": "Shop",
        "connection": "shop",
        "catalog": "prod",
        "namespace": "shop_raw",
        "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
    }
)


async def test_only_owners_define_ingestions(actors: Actors) -> None:
    await actors.connections(actors.users["olivia"]).create("sales", SHOP)
    max_ = actors.ingestions(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create("sales", SHOP_INGESTION)
    await actors.ingestions(actors.users["olivia"]).create("sales", SHOP_INGESTION)
    with pytest.raises(ForbiddenError):
        await max_.update("sales", "shop", IngestionUpdate(namespace="other"))
    with pytest.raises(ForbiddenError):
        await max_.delete("sales", "shop")


# Who started the runs Max starts, as a run tells it.
MAX = RunStarter(display_name="Max", email="max@example.com", name=None)


async def test_members_run_ingestions(actors: Actors) -> None:
    await actors.connections(actors.users["olivia"]).create("sales", SHOP)
    await actors.ingestions(actors.users["olivia"]).create("sales", SHOP_INGESTION)
    max_ = actors.ingestions(actors.users["max"])
    max_runs = actors.runs(actors.users["max"])

    run = await max_.start_run("sales", "shop")
    cancelled = await max_runs.cancel("sales", run.id)

    assert [p.slug for p in await max_.list("sales")] == ["shop"]
    assert [r.id for r in await max_.list_runs("sales", "shop", 5)] == [run.id]
    assert cancelled.status == RunStatus.CANCELLED
    assert RunRead.model_validate(run).started_by == MAX
    assert RunRead.model_validate(cancelled).started_by == MAX
    nina = actors.ingestions(actors.users["nina"])
    nina_runs = actors.runs(actors.users["nina"])
    with pytest.raises(NotFoundError):
        await nina.start_run("sales", "shop")
    with pytest.raises(NotFoundError):
        await nina_runs.logs("sales", run.id, after=0, limit=10)


# --- Transformations --------------------------------------------------------------------

SHOP_TRANSFORMATION = TypeAdapter[Any](TransformationCreate).validate_python(
    {
        "slug": "shop",
        "display_name": "Shop",
        "kind": "dbt",
        "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
        "catalog": "prod",
        "namespace": "analytics",
    }
)


async def test_only_owners_define_transformations(actors: Actors) -> None:
    max_ = actors.transformations(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create("sales", SHOP_TRANSFORMATION)
    await actors.transformations(actors.users["olivia"]).create("sales", SHOP_TRANSFORMATION)
    with pytest.raises(ForbiddenError):
        await max_.update("sales", "shop", TransformationUpdate(namespace="dev"))
    with pytest.raises(ForbiddenError):
        await max_.delete("sales", "shop")


async def test_members_run_transformations(actors: Actors) -> None:
    await actors.transformations(actors.users["olivia"]).create("sales", SHOP_TRANSFORMATION)
    max_ = actors.transformations(actors.users["max"])
    max_runs = actors.runs(actors.users["max"])

    run = await max_.start_run("sales", "shop", {})
    cancelled = await max_runs.cancel("sales", run.id)

    assert [t.slug for t in await max_.list("sales")] == ["shop"]
    assert [r.id for r in await max_.list_runs("sales", "shop", 5)] == [run.id]
    assert cancelled.status == RunStatus.CANCELLED
    assert RunRead.model_validate(run).started_by == MAX
    nina = actors.transformations(actors.users["nina"])
    nina_runs = actors.runs(actors.users["nina"])
    with pytest.raises(NotFoundError):
        await nina.start_run("sales", "shop", {})
    with pytest.raises(NotFoundError):
        await nina_runs.cancel("sales", run.id)


async def test_only_owners_publish_workspace_code(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    [_, shared] = await actors.workspaces(max_).list("sales")
    await actors.workspaces(max_).create_file(
        "sales", shared.id, WorkspaceFileCreate(path="shop/dbt_project.yml", content="name: shop")
    )
    code = {"kind": "workspace", "folder": "shop", "main": "dbt_project.yml"}
    await actors.transformations(olivia).create(
        "sales", SHOP_TRANSFORMATION.model_copy(update={"code": code_settings(code)})
    )
    max_transformations = actors.transformations(max_)

    with pytest.raises(ForbiddenError):
        await max_transformations.publish("sales", "shop")
    version = await actors.transformations(olivia).publish("sales", "shop")

    # Members see the versions and what publishing would change, and run the latest.
    assert [v.number for v in await max_transformations.list_versions("sales", "shop")] == [1]
    assert (await max_transformations.changes("sales", "shop")).version == 1
    await max_transformations.start_run("sales", "shop", {})
    assert (version.number, version.published_by) == (1, olivia.user_id)
    nina = actors.transformations(actors.users["nina"])
    for call in (
        nina.publish("sales", "shop"),
        nina.list_versions("sales", "shop"),
        nina.get_version("sales", "shop", 1),
        nina.changes("sales", "shop"),
    ):
        with pytest.raises(NotFoundError):
            await call


# --- Jobs -------------------------------------------------------------------------------

NIGHTLY = JobCreate(
    slug="nightly",
    display_name="Nightly",
    target=TargetRef(kind=TargetKind.TRANSFORMATION, slug="shop"),
)


async def test_only_owners_define_jobs(actors: Actors) -> None:
    await actors.transformations(actors.users["olivia"]).create("sales", SHOP_TRANSFORMATION)
    max_ = actors.jobs(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create("sales", NIGHTLY)
    await actors.jobs(actors.users["olivia"]).create("sales", NIGHTLY)
    with pytest.raises(ForbiddenError):
        await max_.update("sales", "nightly", JobUpdate(enabled=False))
    with pytest.raises(ForbiddenError):
        await max_.delete("sales", "nightly")


async def test_members_run_jobs(actors: Actors) -> None:
    await actors.transformations(actors.users["olivia"]).create("sales", SHOP_TRANSFORMATION)
    await actors.jobs(actors.users["olivia"]).create("sales", NIGHTLY)
    max_ = actors.jobs(actors.users["max"])

    run = await max_.start_run("sales", "nightly")

    assert [j.slug for j in await max_.list("sales")] == ["nightly"]
    assert [r.id for r in await max_.list_runs("sales", "nightly", 5)] == [run.id]
    assert RunRead.model_validate(run).started_by == MAX
    with pytest.raises(NotFoundError):
        await actors.jobs(actors.users["nina"]).start_run("sales", "nightly")


# --- Shares ---------------------------------------------------------------------------

PARTNERS = ShareCreate(slug="partners", display_name="Partners")
ORDERS = EndpointCreate(
    slug="orders", display_name="Orders", sql="SELECT * FROM prod.bronze.orders"
)


async def test_only_owners_define_shares_and_their_endpoints(actors: Actors) -> None:
    max_ = actors.sharing(actors.users["max"])
    olivia = actors.sharing(actors.users["olivia"])

    with pytest.raises(ForbiddenError):
        await max_.create_share("sales", PARTNERS)
    await olivia.create_share("sales", PARTNERS)
    with pytest.raises(ForbiddenError):
        await max_.update_share("sales", "partners", ShareUpdate(display_name="All"))
    with pytest.raises(ForbiddenError):
        await max_.create_endpoint("sales", "partners", ORDERS)
    await olivia.create_endpoint("sales", "partners", ORDERS)
    with pytest.raises(ForbiddenError):
        await max_.update_endpoint(
            "sales", "partners", "orders", EndpointUpdate(display_name="All orders")
        )
    with pytest.raises(ForbiddenError):
        await max_.delete_endpoint("sales", "partners", "orders")
    with pytest.raises(ForbiddenError):
        await max_.delete_share("sales", "partners")

    await max_.call("sales", "partners", "orders", [], protocol="http")
    assert [s.slug for s in await max_.list_shares("sales")] == ["partners"]
    assert [e.slug for e in await max_.list_endpoints("sales", "partners")] == ["orders"]
    assert (await max_.get_endpoint("sales", "partners", "orders")).sql == ORDERS.sql
    await olivia.delete_share("sales", "partners")
    with pytest.raises(NotFoundError):
        await actors.sharing(actors.users["nina"]).create_share("sales", PARTNERS)


async def test_only_owners_give_shares(actors: Actors) -> None:
    await actors.sharing(actors.users["olivia"]).create_share("sales", PARTNERS)
    nina = ConsumerAdd(email="nina@example.com")

    with pytest.raises(ForbiddenError):
        await actors.sharing(actors.users["max"]).add_consumer("sales", "partners", nina)
    added = await actors.sharing(actors.users["olivia"]).add_consumer("sales", "partners", nina)

    # Members see who else may read it.
    consumers = await actors.sharing(actors.users["max"]).list_consumers("sales", "partners")
    assert [c.email for c in consumers] == ["nina@example.com"]
    with pytest.raises(ForbiddenError):
        await actors.sharing(actors.users["max"]).remove_consumer(
            "sales", "partners", added.user_id
        )


async def test_consumers_call_what_is_given_to_them_and_see_nothing_else(
    actors: Actors,
) -> None:
    olivia = actors.sharing(actors.users["olivia"])
    for share in ("partners", "secret"):
        await olivia.create_share("sales", PARTNERS.model_copy(update={"slug": share}))
        await olivia.create_endpoint("sales", share, ORDERS)
    nina = actors.sharing(actors.users["nina"])

    with pytest.raises(NotFoundError, match="Project 'sales' not found"):
        await nina.call("sales", "partners", "orders", [], protocol="http")
    assert await nina.shared() == []

    added = await olivia.add_consumer("sales", "partners", ConsumerAdd(email="nina@example.com"))

    await nina.call("sales", "partners", "orders", [], protocol="http")
    shared = await nina.shared()
    assert [(s.project, s.slug, [e.slug for e in s.endpoints]) for s in shared] == [
        ("sales", "partners", ["orders"])
    ]
    for other in ("secret", "missing"):
        with pytest.raises(NotFoundError, match="Project 'sales' not found"):
            await nina.call("sales", other, "orders", [], protocol="http")
    with pytest.raises(NotFoundError, match="Endpoint 'missing' not found"):
        await nina.call("sales", "partners", "missing", [], protocol="http")
    with pytest.raises(NotFoundError):
        await nina.get_share("sales", "partners")
    with pytest.raises(NotFoundError):
        await nina.get_endpoint("sales", "partners", "orders")
    with pytest.raises(NotFoundError):
        await nina.list_consumers("sales", "partners")
    with pytest.raises(NotFoundError):
        await nina.update_share("sales", "partners", ShareUpdate(display_name="Mine"))

    await olivia.remove_consumer("sales", "partners", added.user_id)
    with pytest.raises(NotFoundError):
        await nina.call("sales", "partners", "orders", [], protocol="http")
    assert len(actors.query_engine.runs) == 1


# --- Members ----------------------------------------------------------------------------


async def test_members_see_who_is_in_the_project(actors: Actors) -> None:
    members = await actors.members(actors.users["max"]).list("sales")

    assert {(m.email, m.role) for m in members} == {
        ("olivia@example.com", ProjectRole.OWNER),
        ("max@example.com", ProjectRole.MEMBER),
    }


async def test_owner_invites_someone_new(actors: Actors) -> None:
    added = await actors.members(actors.users["olivia"]).add(
        "sales", MemberAdd(email="New.Person@Example.com")
    )

    assert (added.email, added.pending, added.role) == (
        "new.person@example.com",
        True,
        ProjectRole.MEMBER,
    )


async def test_members_cannot_change_members(actors: Actors) -> None:
    max_id = actors.users["max"].user_id
    assert max_id is not None
    max_ = actors.members(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.add("sales", MemberAdd(email="friend@example.com"))
    with pytest.raises(ForbiddenError):
        await max_.update("sales", max_id, MemberUpdate(role=ProjectRole.OWNER))


async def test_adding_a_member_twice_is_a_conflict(actors: Actors) -> None:
    with pytest.raises(ConflictError):
        await actors.members(actors.users["olivia"]).add(
            "sales", MemberAdd(email="max@example.com")
        )


async def test_the_last_owner_stays(actors: Actors) -> None:
    olivia = actors.users["olivia"]
    assert olivia.user_id is not None
    members = actors.members(olivia)

    with pytest.raises(ConflictError, match="needs an owner"):
        await members.update("sales", olivia.user_id, MemberUpdate(role=ProjectRole.MEMBER))
    with pytest.raises(ConflictError, match="needs an owner"):
        await members.remove("sales", olivia.user_id)


async def test_owner_hands_over_and_leaves(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    assert olivia.user_id is not None and max_.user_id is not None
    members = actors.members(olivia)

    await members.update("sales", max_.user_id, MemberUpdate(role=ProjectRole.OWNER))
    await members.remove("sales", olivia.user_id)

    assert await actors.projects(olivia).list() == []


# --- Users ------------------------------------------------------------------------------


async def test_only_platform_admins_manage_users(actors: Actors) -> None:
    with pytest.raises(ForbiddenError):
        await actors.users_of(actors.users["olivia"]).list()


async def test_platform_admins_are_operators_of_the_catalog_server_while_admin(
    actors: Actors,
) -> None:
    users = actors.users_of(LOCAL_PRINCIPAL)
    grace = await users.create(UserCreate(email="grace@example.com", is_platform_admin=True))
    subject = f"user:{grace.id}"
    assert actors.catalog_server.operator_subjects == {subject}

    await users.update(grace.id, UserUpdate(is_platform_admin=False))
    assert actors.catalog_server.operator_subjects == set()

    await users.update(grace.id, UserUpdate(is_platform_admin=True))
    await users.delete(grace.id)
    assert actors.catalog_server.operator_subjects == set()


async def test_admin_role_is_not_changed_when_the_catalog_server_fails(actors: Actors) -> None:
    users = actors.users_of(LOCAL_PRINCIPAL)
    nina = actors.users["nina"]
    assert nina.user_id is not None
    actors.catalog_server.fail = True

    with pytest.raises(CatalogServerError):
        await users.update(nina.user_id, UserUpdate(is_platform_admin=True))

    await actors.session.rollback()
    actors.catalog_server.fail = False
    assert not any(u.is_platform_admin for u in await users.list() if u.id == nina.user_id)


async def test_admins_cannot_lock_themselves_out(actors: Actors) -> None:
    admin_user = await admit(actors.session, identity("ada"), frozenset({"ada@example.com"}))
    assert admin_user is not None
    users = actors.users_of(principal_of(admin_user, ()))

    with pytest.raises(ConflictError):
        await users.update(admin_user.id, UserUpdate(is_platform_admin=False))
    with pytest.raises(ConflictError):
        await users.delete(admin_user.id)


async def test_removing_a_user_removes_their_memberships(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None

    await actors.users_of(LOCAL_PRINCIPAL).delete(max_.user_id)

    members = await actors.members(LOCAL_PRINCIPAL).list("sales")
    assert [m.email for m in members] == ["olivia@example.com"]


# --- Admission --------------------------------------------------------------------------


async def test_admission_binds_a_registered_email(session: AsyncSession) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    user = await admit(session, identity("pat"), frozenset())

    assert user is not None
    assert (user.issuer, user.subject, user.display_name) == (ISSUER, "sub-pat", "Pat")


async def test_admission_needs_a_verified_email(session: AsyncSession) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    assert await admit(session, identity("pat", verified=False), frozenset()) is None


async def test_admission_creates_configured_platform_admins(session: AsyncSession) -> None:
    user = await admit(session, identity("ada"), frozenset({"ada@example.com"}))

    assert user is not None
    assert user.is_platform_admin


async def test_admission_promotes_but_never_demotes(session: AsyncSession) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    promoted = await admit(session, identity("pat"), frozenset({"pat@example.com"}))
    again = await admit(session, identity("pat"), frozenset())

    assert promoted is not None and again is not None
    assert again.is_platform_admin
