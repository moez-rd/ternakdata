"""The access rules (control_plane.access), as every service applies them."""

import uuid
from collections.abc import AsyncIterator, Coroutine
from typing import Any
from uuid import UUID

import pytest
from pydantic import TypeAdapter
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import UsableAccounts
from control_plane.auth.principal import LOCAL_PRINCIPAL, Identity, Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.catalogs.schemas import CatalogCreate, CatalogUpdate
from control_plane.catalogs.service import CatalogService
from control_plane.connections.models import Connection
from control_plane.connections.schemas import ConnectionCreate, ConnectionUpdate
from control_plane.connections.service import ConnectionService
from control_plane.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    NameTakenError,
    NotFoundError,
)
from control_plane.grants.applier import AccessApplier
from control_plane.grants.losses import LossWaitsError
from control_plane.grants.schemas import GrantGive
from control_plane.grants.service import GrantService
from control_plane.ids import short_id
from control_plane.ingestions.schemas import IngestionCreate, IngestionUpdate
from control_plane.ingestions.service import IngestionService
from control_plane.issuer.subjects import Access, ProjectSubject, SubjectRole, all_people, owners
from control_plane.jobs.schemas import JobCreate, JobUpdate
from control_plane.jobs.service import JobService
from control_plane.members.models import ProjectRole
from control_plane.members.schemas import MemberAdd, MemberUpdate
from control_plane.members.service import MemberService
from control_plane.ports import (
    CatalogObjectNotFoundError,
    QueryFailedError,
    TableNotFoundError,
)
from control_plane.projects.models import Project
from control_plane.projects.schemas import ProjectCreate, ProjectUpdate
from control_plane.projects.service import ProjectService
from control_plane.queries.service import QueryService
from control_plane.runs.models import RunStatus
from control_plane.runs.schemas import RunRead, RunStarter
from control_plane.runs.service import RunService
from control_plane.runtime import Runtime
from control_plane.service_accounts.schemas import (
    ServiceAccountCreate,
    ServiceAccountUpdate,
    TokenCreate,
)
from control_plane.service_accounts.service import ServiceAccountService
from control_plane.sharing.objects.query_endpoint import EndpointCreate, EndpointUpdate
from control_plane.sharing.schemas import CollectionCreate, CollectionUpdate, ConsumerAdd
from control_plane.sharing.service import SharingService
from control_plane.targets.models import TargetKind
from control_plane.targets.schemas import TargetRef
from control_plane.transformations.models import Transformation
from control_plane.transformations.schemas import TransformationCreate, TransformationUpdate
from control_plane.transformations.service import TransformationService
from control_plane.users.admission import admit, principal_of
from control_plane.users.models import User
from control_plane.users.schemas import UserCreate, UserUpdate
from control_plane.users.service import UserService
from control_plane.volumes.schemas import UploadCreate, VolumeCreate, VolumeUpdate
from control_plane.volumes.service import VolumeService
from control_plane.workspaces.models import Workspace, WorkspaceFile
from control_plane.workspaces.schemas import (
    WorkspaceCreate,
    WorkspaceFileCreate,
    WorkspaceFileSave,
    WorkspaceUpdate,
)
from control_plane.workspaces.service import WorkspaceService
from tests.conftest import (
    FakeCatalogServer,
    FakePostgresProbe,
    FakeQueryEngine,
    FakeVolumeStorage,
    apply_waiting,
    make_table,
)

pytestmark = pytest.mark.anyio

ISSUER = "https://idp.test"
# PLATFORM_ADMINS, where Ada gets in without being registered.
ADMINS = frozenset({"ada@example.com"})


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
    """Project sales with catalog prod, holding bronze.orders: Olivia owns it, Max is a member,
    Nina is not in it."""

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
        self.sales = ""  # its id

    async def setup(self) -> None:
        admin = LOCAL_PRINCIPAL
        sales = await self.projects(admin).create(ProjectCreate(display_name="Sales"))
        self.sales = sales.short_id
        await self.projects(admin).create(ProjectCreate(display_name="Finance"))
        prod = await self.catalogs(admin).create(
            self.sales, CatalogCreate(sql_name="prod", display_name="P")
        )
        self.catalog_server.add_table(prod.id, make_table())
        members = self.members(admin)
        await members.add(self.sales, MemberAdd(email="olivia@example.com", role=ProjectRole.OWNER))
        await members.add(self.sales, MemberAdd(email="max@example.com"))
        await self.users_of(admin).create(UserCreate(email="nina@example.com"))
        for name in ("olivia", "max", "nina"):
            user = await self.log_in(name)
            assert user is not None
            self.users[name] = principal_of(user, ())

    async def log_in(self, name: str, platform_admins: frozenset[str] = frozenset()) -> User | None:
        applier = self.runtime.applier(self.session)
        return await admit(self.session, identity(name), platform_admins, applier)

    def grants(self, principal: Principal) -> GrantService:
        return self.runtime.grants(self.session, principal)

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

    def service_accounts(self, principal: Principal) -> ServiceAccountService:
        return self.runtime.service_accounts(self.session, principal)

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


@pytest.fixture
async def loader(actors: Actors) -> str:
    """A service account of project sales for targets to run as. Its id."""
    accounts = actors.service_accounts(LOCAL_PRINCIPAL)
    return (await accounts.create(actors.sales, ServiceAccountCreate(name="loader"))).short_id


def prod_for(receiver: dict[str, Any], access: str = "read") -> GrantGive:
    """The request that gives the receiver access to catalog prod."""
    return GrantGive.model_validate(
        {"receiver": receiver, "object": {"catalog": "prod"}, "access": access}
    )


@pytest.fixture
async def reader(actors: Actors, loader: str) -> str:
    """The same account, once it may read catalog prod. Its id."""
    receiver = {"kind": "service_account", "id": loader}
    await actors.grants(LOCAL_PRINCIPAL).give(actors.sales, prod_for(receiver))
    return loader


# --- Projects ---------------------------------------------------------------------------


async def test_people_see_only_their_projects(actors: Actors) -> None:
    for name in ("olivia", "max"):
        assert [p.display_name for p in await actors.projects(actors.users[name]).list()] == [
            "Sales"
        ]
    assert await actors.projects(actors.users["nina"]).list() == []
    assert len(await actors.projects(LOCAL_PRINCIPAL).list()) == 2


async def test_other_projects_do_not_exist_for_them(actors: Actors) -> None:
    nina = actors.users["nina"]

    with pytest.raises(NotFoundError, match=f"Project '{actors.sales}' not found"):
        await actors.projects(nina).get(actors.sales)
    with pytest.raises(NotFoundError):
        await actors.catalogs(nina).list(actors.sales)


async def test_only_platform_admins_create_and_delete_projects(actors: Actors) -> None:
    olivia = actors.users["olivia"]

    with pytest.raises(ForbiddenError):
        await actors.projects(olivia).create(ProjectCreate(display_name="Mine"))
    with pytest.raises(ForbiddenError):
        await actors.projects(olivia).delete(actors.sales, confirm_name="Sales")


async def test_only_owners_rename_a_project(actors: Actors) -> None:
    update = ProjectUpdate(display_name="Sales Team")

    with pytest.raises(ForbiddenError):
        await actors.projects(actors.users["max"]).rename(actors.sales, update)
    renamed = await actors.projects(actors.users["olivia"]).rename(actors.sales, update)

    assert renamed.display_name == "Sales Team"


# --- Catalogs ---------------------------------------------------------------------------


async def test_members_work_with_catalogs(actors: Actors) -> None:
    catalogs = actors.catalogs(actors.users["max"])

    assert [c.sql_name for c in await catalogs.list(actors.sales)] == ["prod"]
    assert await catalogs.list_namespaces(actors.sales, "prod") == [("bronze",)]


async def test_owners_manage_volumes_and_members_read_the_open_ones(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    landing = VolumeCreate(namespace="shop_raw", name="landing")

    with pytest.raises(ForbiddenError):
        await actors.volumes(max_).create(actors.sales, "prod", landing)
    volume = (await actors.volumes(olivia).create(actors.sales, "prod", landing)).volume
    await actors.volume_storage.write(volume.catalog.bucket, volume.id, "raw/a.csv", b"a")

    files = actors.volumes(max_)
    assert [seen.volume.name for seen in await files.list(actors.sales, "prod")] == ["landing"]
    listing = (
        await files.list_folder(actors.sales, "prod", "shop_raw", "landing", "raw", None, 10)
    )[2]
    assert [e.path for e in listing.entries] == ["raw/a.csv"]
    with pytest.raises(ForbiddenError):
        await files.delete_file(actors.sales, "prod", "shop_raw", "landing", "raw/a.csv")
    with pytest.raises(ForbiddenError):
        await files.rename(actors.sales, "prod", "shop_raw", "landing", VolumeUpdate(name="inbox"))
    with pytest.raises(ForbiddenError):
        await files.delete(actors.sales, "prod", "shop_raw", "landing", "landing")

    for call in [
        actors.volumes(nina).list(actors.sales, "prod"),
        actors.volumes(nina).list_folder(actors.sales, "prod", "shop_raw", "landing", "", None, 10),
    ]:
        with pytest.raises(NotFoundError):
            await call


async def test_an_upload_is_its_starters_alone(actors: Actors) -> None:
    olivia = actors.users["olivia"]
    volume = (actors.sales, "prod", "shop_raw", "landing")
    await actors.volumes(olivia).create(
        actors.sales, "prod", VolumeCreate(namespace="shop_raw", name="landing")
    )
    upload = (
        await actors.volumes(olivia).start_upload(*volume, UploadCreate(path="a.csv", size=3))
    )[2].id

    async def part() -> AsyncIterator[bytes]:
        yield b"abc"

    # Who may write the volume, as its owner does.
    ada = await actors.log_in("ada", ADMINS)
    assert ada is not None
    hijacker = actors.volumes(principal_of(ada, ()))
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
    [own, shared] = await actors.workspaces(max_).list(actors.sales)
    assert (own.private, own.builtin, shared.private, shared.builtin) == (True, True, False, True)
    await actors.workspaces(max_).create_file(
        actors.sales, own.id, WorkspaceFileCreate(path="a.sql")
    )

    # Not even owners or platform admins: a private workspace is its member's alone.
    for other in (olivia, LOCAL_PRINCIPAL):
        assert own.id not in [w.id for w in await actors.workspaces(other).list(actors.sales)]
        workspaces = actors.workspaces(other)
        for call in (
            workspaces.get(actors.sales, own.id),
            workspaces.list_folder(actors.sales, own.id, ""),
            workspaces.read(actors.sales, own.id, "a.sql"),
            workspaces.create_file(actors.sales, own.id, WorkspaceFileCreate(path="b.sql")),
            workspaces.save(
                actors.sales, own.id, "a.sql", WorkspaceFileSave(content="x", revision=1)
            ),
            workspaces.delete_file(actors.sales, own.id, "a.sql", None),
        ):
            with pytest.raises(NotFoundError):
                await call
    with pytest.raises(NotFoundError):
        await actors.workspaces(nina).list(actors.sales)


async def test_a_private_workspace_goes_when_its_member_leaves(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    [own, shared] = await actors.workspaces(max_).list(actors.sales)
    await actors.workspaces(max_).create_file(
        actors.sales, own.id, WorkspaceFileCreate(path="a.sql")
    )

    await actors.members(actors.users["olivia"]).remove(actors.sales, max_.user_id)
    await actors.members(actors.users["olivia"]).add(
        actors.sales, MemberAdd(email="max@example.com")
    )

    [again, still_shared] = await actors.workspaces(max_).list(actors.sales)
    assert again.id != own.id and still_shared.id == shared.id
    assert await actors.workspaces(max_).list_folder(actors.sales, again.id, "") == []


async def test_every_member_reads_and_writes_the_projects_shared_workspace(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    [_, shared] = await actors.workspaces(max_).list(actors.sales)
    [_, olivia_shared] = await actors.workspaces(olivia).list(actors.sales)
    assert shared.id == olivia_shared.id

    files = actors.workspaces(max_)
    file, _ = await files.create_file(
        actors.sales, shared.id, WorkspaceFileCreate(path="q.sql", content="1")
    )
    assert file.editor is not None and file.editor.display_name == "Max"
    await files.save(
        actors.sales, shared.id, "q.sql", WorkspaceFileSave(content="2", revision=file.revision)
    )
    _, content = await actors.workspaces(olivia).read(actors.sales, shared.id, "q.sql")
    assert content == b"2"
    assert [w.id for w in await actors.workspaces(LOCAL_PRINCIPAL).list(actors.sales)] == [
        shared.id
    ]
    with pytest.raises(NotFoundError):
        await actors.workspaces(nina).read(actors.sales, shared.id, "q.sql")


async def add_workspace(actors: Actors, who: Principal, name: str, *, private: bool) -> str:
    data = WorkspaceCreate(display_name=name, private=private)
    return (await actors.workspaces(who).create(actors.sales, data)).id


async def test_an_added_private_workspace_is_its_members_alone(actors: Actors) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    drafts = await add_workspace(actors, max_, "Drafts", private=True)
    await actors.workspaces(max_).create_file(
        actors.sales, drafts, WorkspaceFileCreate(path="a.sql")
    )

    for other in (olivia, LOCAL_PRINCIPAL):
        workspaces = actors.workspaces(other)
        assert drafts not in [w.id for w in await workspaces.list(actors.sales)]
        for call in (
            workspaces.get(actors.sales, drafts),
            workspaces.read(actors.sales, drafts, "a.sql"),
            workspaces.rename(actors.sales, drafts, WorkspaceUpdate(display_name="Seen")),
            workspaces.delete(actors.sales, drafts),
        ):
            with pytest.raises(NotFoundError) as refused:
                await call
            assert str(refused.value) == f"Workspace '{drafts}' not found"
    with pytest.raises(NotFoundError):
        await add_workspace(actors, nina, "Drafts", private=True)

    # Names are taken among one's own private ones, or among the shared ones.
    await add_workspace(actors, olivia, "drafts", private=True)
    await add_workspace(actors, olivia, "Drafts", private=False)
    with pytest.raises(NameTakenError):
        await add_workspace(actors, max_, "DRAFTS", private=True)
    with pytest.raises(NameTakenError):
        await add_workspace(actors, max_, "mine", private=True)

    renamed = await actors.workspaces(max_).rename(
        actors.sales, drafts, WorkspaceUpdate(display_name="Sketches")
    )
    assert (renamed.display_name, renamed.can_manage, renamed.file_count) == ("Sketches", True, 1)
    await actors.workspaces(max_).delete(actors.sales, drafts)
    assert drafts not in [w.id for w in await actors.workspaces(max_).list(actors.sales)]


async def test_an_added_shared_workspace_is_managed_by_its_creator_and_owners(
    actors: Actors,
) -> None:
    olivia, max_, nina = (actors.users[name] for name in ("olivia", "max", "nina"))
    olivias = await add_workspace(actors, olivia, "Finance", private=False)
    maxs = await add_workspace(actors, max_, "Reports", private=False)

    async def manageable(who: Principal) -> dict[str, bool]:
        listed = await actors.workspaces(who).list(actors.sales)
        return {w.display_name: w.can_manage for w in listed}

    assert await manageable(max_) == {
        "Mine": False,
        "Shared": False,
        "Finance": False,
        "Reports": True,
    }
    for owner in (olivia, LOCAL_PRINCIPAL):
        assert {name for name, can in (await manageable(owner)).items() if can} == {
            "Finance",
            "Reports",
        }
    # Every member writes in it, whoever added it.
    await actors.workspaces(max_).create_file(
        actors.sales, olivias, WorkspaceFileCreate(path="a.sql")
    )
    for call in (
        actors.workspaces(max_).rename(actors.sales, olivias, WorkspaceUpdate(display_name="X")),
        actors.workspaces(max_).delete(actors.sales, olivias),
    ):
        with pytest.raises(ForbiddenError, match="Only who added workspace 'Finance' and owners"):
            await call
    with pytest.raises(NotFoundError):
        await actors.workspaces(nina).delete(actors.sales, maxs)

    await actors.workspaces(max_).rename(actors.sales, maxs, WorkspaceUpdate(display_name="Plans"))
    await actors.workspaces(olivia).rename(actors.sales, maxs, WorkspaceUpdate(display_name="KPIs"))
    await actors.workspaces(max_).delete(actors.sales, maxs)
    await actors.workspaces(LOCAL_PRINCIPAL).delete(actors.sales, olivias)
    assert await manageable(max_) == {"Mine": False, "Shared": False}


async def test_shared_workspaces_stay_when_who_added_them_leaves(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    assert max_.user_id is not None
    drafts = await add_workspace(actors, max_, "Drafts", private=True)
    reports = await add_workspace(actors, max_, "Reports", private=False)
    for id_ in (drafts, reports):
        await actors.workspaces(max_).create_file(
            actors.sales, id_, WorkspaceFileCreate(path="a.sql")
        )

    await actors.members(olivia).remove(actors.sales, max_.user_id)

    left = await actors.session.scalars(
        select(WorkspaceFile.workspace_id).join(Workspace).order_by(Workspace.display_name)
    )
    [kept] = left.all()
    assert short_id(kept) == reports
    # Back in the project, it is no longer theirs to manage: owners only.
    await actors.members(olivia).add(actors.sales, MemberAdd(email="max@example.com"))
    assert (await actors.workspaces(max_).get(actors.sales, reports)).can_manage is False
    with pytest.raises(ForbiddenError):
        await actors.workspaces(max_).delete(actors.sales, reports)
    await actors.workspaces(olivia).delete(actors.sales, reports)


async def test_a_member_adds_so_many_workspaces(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    # The tests' limit: 3 per member, private and shared together.
    first = await add_workspace(actors, max_, "One", private=True)
    await add_workspace(actors, max_, "Two", private=False)
    await add_workspace(actors, max_, "Three", private=False)

    for private in (True, False):
        with pytest.raises(ConflictError, match="You have added 3 workspaces to this project"):
            await add_workspace(actors, max_, "Four", private=private)
    await add_workspace(actors, olivia, "Four", private=False)
    await actors.workspaces(max_).delete(actors.sales, first)
    await add_workspace(actors, max_, "Five", private=True)


async def test_a_private_workspace_is_no_code_source(actors: Actors, loader: str) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    maxs = await add_workspace(actors, max_, "Secret plans", private=True)
    own = await add_workspace(actors, olivia, "Drafts", private=True)

    for id_ in (maxs, own):
        code = {"kind": "workspace", "workspace_id": id_, "folder": "", "main": "main.py"}
        data = TypeAdapter[Any](TransformationCreate).validate_python(
            DAILY | {"run_as_id": loader, "code": code}
        )
        python = IngestionCreate.model_validate(
            {
                "display_name": "Orders",
                "catalog": "prod",
                "namespace": "shop_raw",
                "run_as_id": loader,
                "source": code | {"kind": "python", "function": "shop"},
            }
        )
        for call in (
            actors.transformations(olivia).create(actors.sales, data),
            actors.ingestions(olivia).create(actors.sales, python),
        ):
            with pytest.raises(InvalidRequestError) as refused:
                await call
            assert str(refused.value) == f"Project 'Sales' has no shared workspace '{id_}'"


SQL = "SELECT * FROM prod.bronze.orders"


async def test_members_query_their_projects_only(actors: Actors) -> None:
    await actors.queries(actors.users["max"]).run(actors.sales, SQL, 10)
    with pytest.raises(NotFoundError):
        await actors.queries(actors.users["nina"]).run(actors.sales, SQL, 10)

    assert len(actors.query_engine.runs) == 1


async def test_each_query_runs_as_who_asks_for_it(actors: Actors, reader: str) -> None:
    ada = await actors.log_in("ada", ADMINS)
    account = await actors.session.scalar(select(User).where(User.short_id == reader))
    assert ada is not None and account is not None
    max_ = actors.users["max"]
    callers = (
        max_,
        # A platform admin, who is not a member of the project.
        principal_of(ada, ()),
        principal_of(account, ()),
        LOCAL_PRINCIPAL,
    )

    for caller in callers:
        await actors.queries(caller).run(actors.sales, SQL, 10)

    assert [str(subject) for subject in actors.query_engine.subjects] == [
        f"project:{account.project_id}:{who}:read"
        for who in (f"user:{max_.user_id}", f"user:{ada.id}", f"sa:{account.id}", "user:local")
    ]


async def test_a_removed_member_queries_no_more(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    await actors.queries(max_).run(actors.sales, SQL, 10)
    await actors.members(actors.users["olivia"]).remove(actors.sales, max_.user_id)

    with pytest.raises(NotFoundError):
        await actors.queries(max_).run(actors.sales, SQL, 10)

    assert len(actors.query_engine.runs) == 1


async def test_an_endpoint_runs_as_its_account_whoever_calls_it(
    actors: Actors, reader: str
) -> None:
    olivia = actors.sharing(actors.users["olivia"])
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    await olivia.add_to_collection(actors.sales, partners, orders)
    await olivia.add_consumer(actors.sales, partners, ConsumerAdd(email="nina@example.com"))
    account = await actors.session.scalar(select(User).where(User.short_id == reader))
    assert account is not None

    for caller in (actors.users["max"], actors.users["nina"], LOCAL_PRINCIPAL):
        await actors.sharing(caller).call(actors.sales, orders, [], protocol="http")

    subjects = {str(subject) for subject in actors.query_engine.subjects}
    assert subjects == {f"project:{account.project_id}:sa:{account.id}:read"}
    assert len(actors.query_engine.runs) == 3


async def test_only_owners_manage_catalogs(actors: Actors) -> None:
    max_ = actors.catalogs(actors.users["max"])
    olivia = actors.catalogs(actors.users["olivia"])
    new = CatalogCreate(sql_name="dev", display_name="Dev")

    with pytest.raises(ForbiddenError):
        await max_.create(actors.sales, new)
    with pytest.raises(ForbiddenError):
        await max_.update(actors.sales, "prod", CatalogUpdate(display_name="Production"))
    with pytest.raises(ForbiddenError):
        await max_.delete(actors.sales, "prod", confirm_sql_name="prod")
    with pytest.raises(ForbiddenError):
        await max_.create_namespace(actors.sales, "prod", ("silver",))
    await olivia.create_namespace(actors.sales, "prod", ("silver",))
    with pytest.raises(ForbiddenError):
        await max_.delete_namespace(actors.sales, "prod", ("silver",))
    assert (await olivia.create(actors.sales, new)).sql_name == "dev"


# --- Connections ------------------------------------------------------------------------

SHOP: ConnectionCreate = TypeAdapter(ConnectionCreate).validate_python(
    {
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
        await max_.create(actors.sales, SHOP)
    connection = await olivia.create(actors.sales, SHOP)
    with pytest.raises(ForbiddenError):
        await max_.update(
            actors.sales, connection.short_id, ConnectionUpdate(display_name="Shop DB")
        )
    with pytest.raises(ForbiddenError):
        await max_.delete(actors.sales, connection.short_id)


async def test_members_see_connections_but_cannot_use_them(actors: Actors) -> None:
    connection = await actors.connections(actors.users["olivia"]).create(actors.sales, SHOP)
    max_ = actors.connections(actors.users["max"])

    assert [c.display_name for c in await max_.list(actors.sales)] == ["Shop"]
    with pytest.raises(ForbiddenError):
        await max_.test(actors.sales, connection.short_id)
    with pytest.raises(ForbiddenError):
        await max_.list_objects(actors.sales, connection.short_id, "public")
    with pytest.raises(NotFoundError):
        await actors.connections(actors.users["nina"]).list(actors.sales)
    assert actors.postgres_probe.logins == []


# --- Ingestions --------------------------------------------------------------------------


def shop_ingestion(connection: Connection, loader: str) -> IngestionCreate:
    return IngestionCreate.model_validate(
        {
            "display_name": "Shop",
            "connection_id": connection.short_id,
            "catalog": "prod",
            "namespace": "shop_raw",
            "run_as_id": loader,
            "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
        }
    )


async def test_only_owners_define_ingestions(actors: Actors, loader: str) -> None:
    connection = await actors.connections(actors.users["olivia"]).create(actors.sales, SHOP)
    max_ = actors.ingestions(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create(actors.sales, shop_ingestion(connection, loader))
    ingestion = await actors.ingestions(actors.users["olivia"]).create(
        actors.sales, shop_ingestion(connection, loader)
    )
    with pytest.raises(ForbiddenError):
        await max_.update(actors.sales, ingestion.short_id, IngestionUpdate(namespace="other"))
    with pytest.raises(ForbiddenError):
        await max_.delete(actors.sales, ingestion.short_id)


# Who started the runs Max starts, as a run tells it.
MAX = RunStarter(display_name="Max", email="max@example.com", name=None)


async def test_members_run_ingestions(actors: Actors, loader: str) -> None:
    connection = await actors.connections(actors.users["olivia"]).create(actors.sales, SHOP)
    ingestion = await actors.ingestions(actors.users["olivia"]).create(
        actors.sales, shop_ingestion(connection, loader)
    )
    max_ = actors.ingestions(actors.users["max"])
    max_runs = actors.runs(actors.users["max"])

    run = await max_.start_run(actors.sales, ingestion.short_id)
    cancelled = await max_runs.cancel(actors.sales, run.id)

    assert [p.display_name for p in await max_.list(actors.sales)] == ["Shop"]
    assert [r.id for r in await max_.list_runs(actors.sales, ingestion.short_id, 5)] == [run.id]
    assert cancelled.status == RunStatus.CANCELLED
    assert RunRead.of(run, UsableAccounts()).started_by == MAX
    assert RunRead.of(cancelled, UsableAccounts()).started_by == MAX
    nina = actors.ingestions(actors.users["nina"])
    nina_runs = actors.runs(actors.users["nina"])
    with pytest.raises(NotFoundError):
        await nina.start_run(actors.sales, ingestion.short_id)
    with pytest.raises(NotFoundError):
        await nina_runs.logs(actors.sales, run.id, after=0, limit=10)


# --- Transformations --------------------------------------------------------------------


def shop_transformation(loader: str) -> Any:
    return TypeAdapter[Any](TransformationCreate).validate_python(
        {
            "display_name": "Shop",
            "kind": "dbt",
            "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
            "catalog": "prod",
            "namespace": "analytics",
            "run_as_id": loader,
        }
    )


async def test_only_owners_define_transformations(actors: Actors, loader: str) -> None:
    max_ = actors.transformations(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create(actors.sales, shop_transformation(loader))
    transformation = await actors.transformations(actors.users["olivia"]).create(
        actors.sales, shop_transformation(loader)
    )
    with pytest.raises(ForbiddenError):
        await max_.update(
            actors.sales, transformation.short_id, TransformationUpdate(namespace="dev")
        )
    with pytest.raises(ForbiddenError):
        await max_.delete(actors.sales, transformation.short_id)


async def test_members_run_transformations(actors: Actors, loader: str) -> None:
    transformation = await actors.transformations(actors.users["olivia"]).create(
        actors.sales, shop_transformation(loader)
    )
    max_ = actors.transformations(actors.users["max"])
    max_runs = actors.runs(actors.users["max"])

    run = await max_.start_run(actors.sales, transformation.short_id, {})
    cancelled = await max_runs.cancel(actors.sales, run.id)

    assert [t.display_name for t in await max_.list(actors.sales)] == ["Shop"]
    assert [r.id for r in await max_.list_runs(actors.sales, transformation.short_id, 5)] == [
        run.id
    ]
    assert cancelled.status == RunStatus.CANCELLED
    assert RunRead.of(run, UsableAccounts()).started_by == MAX
    nina = actors.transformations(actors.users["nina"])
    nina_runs = actors.runs(actors.users["nina"])
    with pytest.raises(NotFoundError):
        await nina.start_run(actors.sales, transformation.short_id, {})
    with pytest.raises(NotFoundError):
        await nina_runs.cancel(actors.sales, run.id)


# --- Jobs -------------------------------------------------------------------------------


def nightly(transformation: Transformation) -> JobCreate:
    return JobCreate(
        display_name="Nightly",
        target=TargetRef(kind=TargetKind.TRANSFORMATION, id=transformation.short_id),
    )


async def test_only_owners_define_jobs(actors: Actors, loader: str) -> None:
    transformation = await actors.transformations(actors.users["olivia"]).create(
        actors.sales, shop_transformation(loader)
    )
    max_ = actors.jobs(actors.users["max"])

    with pytest.raises(ForbiddenError):
        await max_.create(actors.sales, nightly(transformation))
    job = await actors.jobs(actors.users["olivia"]).create(actors.sales, nightly(transformation))
    with pytest.raises(ForbiddenError):
        await max_.update(actors.sales, job.short_id, JobUpdate(enabled=False))
    with pytest.raises(ForbiddenError):
        await max_.delete(actors.sales, job.short_id)


async def test_members_run_jobs(actors: Actors, loader: str) -> None:
    transformation = await actors.transformations(actors.users["olivia"]).create(
        actors.sales, shop_transformation(loader)
    )
    job = await actors.jobs(actors.users["olivia"]).create(actors.sales, nightly(transformation))
    max_ = actors.jobs(actors.users["max"])

    run = await max_.start_run(actors.sales, job.short_id)

    assert [j.display_name for j in await max_.list(actors.sales)] == ["Nightly"]
    assert [r.id for r in await max_.list_runs(actors.sales, job.short_id, 5)] == [run.id]
    assert RunRead.of(run, UsableAccounts()).started_by == MAX
    with pytest.raises(NotFoundError):
        await actors.jobs(actors.users["nina"]).start_run(actors.sales, job.short_id)


# --- Use permission ---------------------------------------------------------------------

# Who has use permission on service account loader, in project sales.
WITH = ("owner", "admin", "given", "itself", "given account")
WITHOUT = ("member", "account")
DAILY = {
    "display_name": "Daily",
    "kind": "python",
    "catalog": "prod",
    "namespace": "analytics",
}


async def use_loader(actors: Actors, loader: str, who: str) -> Principal:
    """The caller `who` names, given use permission on loader where it says so."""
    people = {"owner": "olivia", "given": "max", "member": "max"}
    if who == "admin":
        return LOCAL_PRINCIPAL
    if who in people:
        principal = actors.users[people[who]]
    else:
        accounts = actors.service_accounts(LOCAL_PRINCIPAL)
        if who != "itself":
            await accounts.create(actors.sales, ServiceAccountCreate(name="ci-bot"))
        name = "loader" if who == "itself" else "ci-bot"
        [account] = [a for a in await accounts.list(actors.sales) if a.name == name]
        principal = principal_of(account, ())
    if who.startswith("given"):
        assert principal.user_id is not None
        await actors.service_accounts(actors.users["olivia"]).add_user(
            actors.sales, loader, principal.user_id
        )
    return principal


async def daily(actors: Actors, loader: str, *parameters: dict[str, Any]) -> str:
    """A Python transformation of shared workspace code that runs as loader. Its id."""
    [shared] = await actors.workspaces(LOCAL_PRINCIPAL).list(actors.sales)
    await actors.workspaces(LOCAL_PRINCIPAL).create_file(
        actors.sales, shared.id, WorkspaceFileCreate(path="daily/main.py", content="print(1)")
    )
    data = DAILY | {
        "run_as_id": loader,
        "settings": {"parameters": list(parameters)},
        "code": {
            "kind": "workspace",
            "workspace_id": shared.id,
            "folder": "daily",
            "main": "main.py",
        },
    }
    created = await actors.transformations(actors.users["olivia"]).create(
        actors.sales, TypeAdapter[Any](TransformationCreate).validate_python(data)
    )
    return created.short_id


async def allowed(call: Coroutine[Any, Any, Any]) -> bool:
    try:
        await call
    except ForbiddenError as error:
        assert "Only people who may use service account 'loader' can" in str(error)
        return False
    return True


@pytest.mark.parametrize("who", [*WITH, *WITHOUT])
async def test_publishing_a_transformation_needs_use_permission(
    actors: Actors, loader: str, who: str
) -> None:
    target = await daily(actors, loader)
    caller = await use_loader(actors, loader, who)
    transformations = actors.transformations(caller)

    assert await allowed(transformations.publish(actors.sales, target)) is (who in WITH)

    # Every member sees the versions and what publishing would change.
    versions = await transformations.list_versions(actors.sales, target)
    assert [v.published_by for v in versions] == ([caller.user_id] if who in WITH else [])
    changes = await transformations.changes(actors.sales, target)
    assert changes.version == (1 if who in WITH else None)


@pytest.mark.parametrize("who", [*WITH, *WITHOUT])
async def test_starting_a_run_with_other_parameters_needs_use_permission(
    actors: Actors, loader: str, who: str
) -> None:
    olivia = actors.users["olivia"]
    target = await daily(actors, loader, {"name": "limit", "type": "integer", "default": "100"})
    await actors.transformations(olivia).publish(actors.sales, target)
    connection = await actors.connections(olivia).create(actors.sales, SHOP)
    shop = (
        await actors.ingestions(olivia).create(actors.sales, shop_ingestion(connection, loader))
    ).short_id
    caller = await use_loader(actors, loader, who)

    async def starts(
        service: IngestionService | TransformationService, id_: str, **asked: Any
    ) -> bool:
        call = service.start_run(actors.sales, id_, asked)
        if not await allowed(call):
            return False
        [run] = await service.list_runs(actors.sales, id_, 1)
        assert run.started_by_id == caller.user_id
        await actors.runs(caller).cancel(actors.sales, run.id)
        return True

    transformations, ingestions = actors.transformations(caller), actors.ingestions(caller)
    # A request that spells out the defaults asks for nothing else.
    assert await starts(transformations, target)
    assert await starts(transformations, target, parameters={"limit": 100})
    assert await starts(transformations, target, parameters={"limit": 5}) is (who in WITH)
    assert await starts(ingestions, shop)
    assert await starts(ingestions, shop, full_refresh=False)
    assert await starts(ingestions, shop, full_refresh=True) is (who in WITH)
    assert await starts(ingestions, shop, tables=["orders"]) is (who in WITH)


@pytest.mark.parametrize("who", [*WITH, *WITHOUT])
async def test_a_target_without_defaults_needs_use_permission(
    actors: Actors, loader: str, who: str
) -> None:
    olivia = actors.users["olivia"]
    target = await daily(actors, loader, {"name": "day", "type": "date"})
    await actors.transformations(olivia).publish(actors.sales, target)
    job = await actors.jobs(olivia).create(
        actors.sales,
        JobCreate(
            display_name="Nightly",
            target=TargetRef(kind=TargetKind.TRANSFORMATION, id=target),
            parameters={"parameters": {"day": "2026-12-01"}},
        ),
    )
    caller = await use_loader(actors, loader, who)
    transformations = actors.transformations(caller)

    day = {"parameters": {"day": "2026-12-31"}}
    assert await allowed(transformations.start_run(actors.sales, target, day)) is (who in WITH)
    if who in WITH:
        [run] = await transformations.list_runs(actors.sales, target, 1)
        await actors.runs(caller).cancel(actors.sales, run.id)
        with pytest.raises(InvalidRequestError, match="day: a value is needed"):
            await transformations.start_run(actors.sales, target)
    else:
        # Told what they lack, not to give a value they may not give.
        assert not await allowed(transformations.start_run(actors.sales, target))
    # A job's parameters are its owner's.
    run = await actors.jobs(caller).start_run(actors.sales, job.short_id)
    assert (await actors.runs(caller).cancel(actors.sales, run.id)).status == RunStatus.CANCELLED


@pytest.mark.parametrize("who", ["given", "itself", "given account", "member", "account"])
async def test_use_permission_does_not_make_an_owner(actors: Actors, loader: str, who: str) -> None:
    olivia = actors.users["olivia"]
    connection = await actors.connections(olivia).create(actors.sales, SHOP)
    [_, shared] = await actors.workspaces(olivia).list(actors.sales)
    code = {
        "display_name": "Orders",
        "connection_id": connection.short_id,
        "catalog": "prod",
        "namespace": "shop_raw",
        "run_as_id": loader,
        "source": {
            "kind": "python",
            "workspace_id": shared.id,
            "folder": "",
            "main": "main.py",
            "function": "shop",
        },
    }
    python = await actors.ingestions(olivia).create(
        actors.sales, IngestionCreate.model_validate(code)
    )
    target = await daily(actors, loader)
    orders = (await actors.sharing(olivia).create_endpoint(actors.sales, endpoint(loader))).id
    partners = (await actors.sharing(olivia).create_collection(actors.sales, PARTNERS)).short_id
    caller = await use_loader(actors, loader, who)
    assert caller.user_id is not None

    for call in (
        # Its code gets the connection's secret.
        actors.ingestions(caller).publish(actors.sales, python.short_id),
        actors.ingestions(caller).update(actors.sales, python.short_id, IngestionUpdate()),
        actors.transformations(caller).create(actors.sales, shop_transformation(loader)),
        actors.transformations(caller).update(actors.sales, target, TransformationUpdate()),
        actors.transformations(caller).delete(actors.sales, target),
        actors.jobs(caller).create(
            actors.sales,
            JobCreate(
                display_name="Mine", target=TargetRef(kind=TargetKind.TRANSFORMATION, id=target)
            ),
        ),
        actors.sharing(caller).update_endpoint(actors.sales, orders, EndpointUpdate()),
        actors.sharing(caller).delete_collection(actors.sales, partners),
        actors.service_accounts(caller).add_user(actors.sales, loader, caller.user_id),
        actors.service_accounts(caller).remove_user(actors.sales, loader, caller.user_id),
        actors.service_accounts(caller).list_tokens(actors.sales, loader),
    ):
        with pytest.raises(ForbiddenError, match="Only owners"):
            await call


async def test_an_outsider_learns_nothing_of_use_permission(actors: Actors, loader: str) -> None:
    target = await daily(actors, loader)
    nina = actors.users["nina"]
    assert nina.user_id is not None

    for call in (
        actors.transformations(nina).publish(actors.sales, target),
        actors.transformations(nina).list_versions(actors.sales, target),
        actors.transformations(nina).get_version(actors.sales, target, 1),
        actors.transformations(nina).changes(actors.sales, target),
        actors.transformations(nina).start_run(actors.sales, target, {"parameters": {"x": 1}}),
        actors.transformations(nina).usable_accounts(actors.sales),
        actors.service_accounts(nina).list_users(actors.sales, loader),
        actors.service_accounts(nina).add_user(actors.sales, loader, nina.user_id),
        # Nor can an owner let her in this way.
        actors.service_accounts(actors.users["olivia"]).add_user(
            actors.sales, loader, nina.user_id
        ),
    ):
        with pytest.raises(NotFoundError):
            await call


async def test_use_permission_ends_when_taken_or_when_the_member_leaves(
    actors: Actors, loader: str
) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    assert max_.user_id is not None
    accounts = actors.service_accounts(olivia)
    other = (await accounts.create(actors.sales, ServiceAccountCreate(name="other"))).id

    async def usable() -> list[bool]:
        """Whether Max may use loader, and other."""
        [account] = [a for a in await accounts.list(actors.sales) if a.short_id == loader]
        found = await actors.transformations(max_).usable_accounts(actors.sales)
        return [account.id in found, other in found]

    assert await usable() == [False, False]
    # Twice is once.
    for _ in range(2):
        await accounts.add_user(actors.sales, loader, max_.user_id)
    listed = await actors.service_accounts(max_).list_users(actors.sales, loader)
    assert [m.email for m in listed] == ["max@example.com"]
    assert await usable() == [True, False]
    for _ in range(2):
        await accounts.remove_user(actors.sales, loader, max_.user_id)
    assert await usable() == [False, False]

    await accounts.add_user(actors.sales, loader, max_.user_id)
    await actors.members(olivia).remove(actors.sales, max_.user_id)
    await actors.members(olivia).add(actors.sales, MemberAdd(email="max@example.com"))
    assert await usable() == [False, False]
    assert await accounts.list_users(actors.sales, loader) == []


async def test_who_has_it_already_is_not_given_use_permission(actors: Actors, loader: str) -> None:
    olivia = actors.users["olivia"]
    accounts = actors.service_accounts(olivia)
    itself = await use_loader(actors, loader, "itself")
    assert olivia.user_id is not None and itself.user_id is not None

    for user_id in (olivia.user_id, itself.user_id):
        with pytest.raises(ConflictError, match="already"):
            await accounts.add_user(actors.sales, loader, user_id)


# --- Data sharing -----------------------------------------------------------------------

PARTNERS = CollectionCreate(display_name="Partners")


def endpoint(run_as_id: str, name: str = "Orders") -> EndpointCreate:
    return EndpointCreate(
        display_name=name, run_as_id=run_as_id, sql="SELECT * FROM prod.bronze.orders"
    )


async def test_only_owners_define_endpoints_and_collections(actors: Actors, loader: str) -> None:
    max_ = actors.sharing(actors.users["max"])
    olivia = actors.sharing(actors.users["olivia"])

    with pytest.raises(ForbiddenError):
        await max_.create_endpoint(actors.sales, endpoint(loader))
    orders = (await olivia.create_endpoint(actors.sales, endpoint(loader))).id
    with pytest.raises(ForbiddenError):
        await max_.update_endpoint(actors.sales, orders, EndpointUpdate(display_name="All orders"))
    with pytest.raises(ForbiddenError):
        await max_.delete_endpoint(actors.sales, orders)
    with pytest.raises(ForbiddenError):
        await max_.create_collection(actors.sales, PARTNERS)
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    with pytest.raises(ForbiddenError):
        await max_.update_collection(actors.sales, partners, CollectionUpdate(display_name="All"))
    with pytest.raises(ForbiddenError):
        await max_.add_to_collection(actors.sales, partners, orders)
    await olivia.add_to_collection(actors.sales, partners, orders)
    with pytest.raises(ForbiddenError):
        await max_.remove_from_collection(actors.sales, partners, orders)
    with pytest.raises(ForbiddenError):
        await max_.delete_collection(actors.sales, partners)

    assert [c.display_name for c in await max_.list_collections(actors.sales)] == ["Partners"]
    assert [e.id for e in await max_.list_collection_endpoints(actors.sales, partners)] == [orders]
    assert [e.id for e in await max_.list_endpoints(actors.sales)] == [orders]
    assert (await max_.get_endpoint(actors.sales, orders)).sql == endpoint(loader).sql
    with pytest.raises(NotFoundError):
        await actors.sharing(actors.users["nina"]).create_endpoint(actors.sales, endpoint(loader))


async def test_members_call_every_endpoint(actors: Actors, reader: str) -> None:
    """Whatever collection holds it, if any, and the protocols it enables."""
    olivia = actors.sharing(actors.users["olivia"])
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    max_ = actors.sharing(actors.users["max"])

    await max_.call(actors.sales, orders, [], protocol="http")
    closed = CollectionCreate(display_name="Closed", protocols=[])
    collection = await olivia.create_collection(actors.sales, closed)
    await olivia.add_to_collection(actors.sales, collection.short_id, orders)
    await max_.call(actors.sales, orders, [], protocol="http")

    assert len(actors.query_engine.runs) == 2
    with pytest.raises(NotFoundError, match="Endpoint 'missing' not found"):
        await max_.call(actors.sales, "missing", [], protocol="http")


async def test_only_owners_give_collections(actors: Actors) -> None:
    olivia, max_ = (actors.sharing(actors.users[name]) for name in ("olivia", "max"))
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    nina = ConsumerAdd(email="nina@example.com")

    with pytest.raises(ForbiddenError):
        await max_.add_consumer(actors.sales, partners, nina)
    added = await olivia.add_consumer(actors.sales, partners, nina)

    # Members see who else may read it.
    consumers = await max_.list_consumers(actors.sales, partners)
    assert [c.email for c in consumers] == ["nina@example.com"]
    with pytest.raises(ForbiddenError):
        await max_.remove_consumer(actors.sales, partners, added.user_id)


async def test_consumers_call_what_is_given_to_them_and_see_nothing_else(
    actors: Actors, reader: str
) -> None:
    olivia = actors.sharing(actors.users["olivia"])
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    await olivia.add_to_collection(actors.sales, partners, orders)
    # One in a collection that is not given to them, and one in none.
    secret = CollectionCreate(display_name="Secret")
    secret_id = (await olivia.create_collection(actors.sales, secret)).short_id
    salaries = endpoint(reader, "Salaries")
    salaries_id = (await olivia.create_endpoint(actors.sales, salaries)).id
    await olivia.add_to_collection(actors.sales, secret_id, salaries_id)
    draft = endpoint(reader, "Draft")
    draft_id = (await olivia.create_endpoint(actors.sales, draft)).id
    nina = actors.sharing(actors.users["nina"])
    unknown = f"Project '{actors.sales}' not found"

    with pytest.raises(NotFoundError, match=unknown):
        await nina.call(actors.sales, orders, [], protocol="http")
    assert await nina.shared() == []

    added = await olivia.add_consumer(actors.sales, partners, ConsumerAdd(email="nina@example.com"))

    await nina.call(actors.sales, orders, [], protocol="http")
    [shared] = await nina.shared()
    assert (shared.project.id, shared.id, shared.display_name) == (
        actors.sales,
        partners,
        "Partners",
    )
    assert [e.display_name for e in shared.endpoints] == ["Orders"]
    assert not {"sql", "run_as"} & shared.endpoints[0].model_dump().keys()
    # What they may not call answers as what does not exist.
    for other in (salaries_id, draft_id, "missing"):
        with pytest.raises(NotFoundError, match=unknown):
            await nina.call(actors.sales, other, [], protocol="http")
    for refused in (
        nina.list_endpoints(actors.sales),
        nina.get_endpoint(actors.sales, orders),
        nina.list_collections(actors.sales),
        nina.get_collection(actors.sales, partners),
        nina.list_collection_endpoints(actors.sales, partners),
        nina.list_consumers(actors.sales, partners),
        nina.update_collection(actors.sales, partners, CollectionUpdate(display_name="Mine")),
        nina.add_to_collection(actors.sales, partners, salaries_id),
    ):
        with pytest.raises(NotFoundError, match=unknown):
            await refused

    await olivia.remove_consumer(actors.sales, partners, added.user_id)
    with pytest.raises(NotFoundError, match=unknown):
        await nina.call(actors.sales, orders, [], protocol="http")
    assert len(actors.query_engine.runs) == 1


async def test_a_consumer_needs_one_collection_that_allows_the_call(
    actors: Actors, reader: str
) -> None:
    olivia = actors.sharing(actors.users["olivia"])
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    nina = actors.sharing(actors.users["nina"])

    async def give(name: str, protocols: list[Any]) -> str:
        data = CollectionCreate(display_name=name, protocols=protocols)
        collection = (await olivia.create_collection(actors.sales, data)).short_id
        await olivia.add_to_collection(actors.sales, collection, orders)
        await olivia.add_consumer(actors.sales, collection, ConsumerAdd(email="nina@example.com"))
        return collection

    async def may_call() -> bool:
        try:
            await nina.call(actors.sales, orders, [], protocol="http")
        except NotFoundError as error:
            assert str(error) == f"Project '{actors.sales}' not found"
            return False
        return True

    await give("Closed", [])
    assert not await may_call()
    partners = await give("Partners", ["http"])
    finance = await give("Finance", ["http"])
    assert await may_call()
    await olivia.delete_collection(actors.sales, partners)
    assert await may_call()
    await olivia.remove_from_collection(actors.sales, finance, orders)
    assert not await may_call()
    await olivia.add_to_collection(actors.sales, finance, orders)
    assert await may_call()
    await olivia.update_collection(actors.sales, finance, CollectionUpdate(protocols=[]))
    assert not await may_call()


async def test_a_consumer_does_not_learn_what_an_endpoint_may_not_read(
    actors: Actors, reader: str, session: AsyncSession
) -> None:
    """The same answer as for a disabled account, also once a catalog it reads is gone."""
    olivia, nina = (actors.sharing(actors.users[name]) for name in ("olivia", "nina"))
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    await olivia.add_to_collection(actors.sales, partners, orders)
    await olivia.add_consumer(actors.sales, partners, ConsumerAdd(email="nina@example.com"))
    unavailable = "Endpoint 'Orders' is unavailable now: ask the owners of its project"

    actors.query_engine.error = TableNotFoundError("prod.bronze.orders")
    with pytest.raises(ConflictError) as told:
        await nina.call(actors.sales, orders, [], protocol="http")
    assert str(told.value) == unavailable
    with pytest.raises(ConflictError, match="'loader': Table prod.bronze.orders not found, or"):
        await olivia.call(actors.sales, orders, [], protocol="http")

    await session.execute(update(Catalog).values(status=CatalogStatus.FAILED))
    with pytest.raises(ConflictError) as told:
        await nina.call(actors.sales, orders, [], protocol="http")
    assert str(told.value) == unavailable


async def test_only_members_learn_why_an_endpoint_is_unavailable(
    actors: Actors, reader: str
) -> None:
    olivia, max_, nina = (actors.sharing(actors.users[n]) for n in ("olivia", "max", "nina"))
    accounts = actors.service_accounts(actors.users["olivia"])
    orders = (await olivia.create_endpoint(actors.sales, endpoint(reader))).id
    partners = (await olivia.create_collection(actors.sales, PARTNERS)).short_id
    await olivia.add_to_collection(actors.sales, partners, orders)
    await accounts.update(actors.sales, reader, ServiceAccountUpdate(enabled=False))

    # Not given to her yet, so it does not exist for her.
    with pytest.raises(NotFoundError):
        await nina.call(actors.sales, orders, [], protocol="http")
    await olivia.add_consumer(actors.sales, partners, ConsumerAdd(email="nina@example.com"))
    with pytest.raises(ConflictError) as told:
        await nina.call(actors.sales, orders, [], protocol="http")
    assert str(told.value) == (
        "Endpoint 'Orders' is unavailable now: ask the owners of its project"
    )
    for member in (olivia, max_):
        with pytest.raises(ConflictError, match="service account 'loader', which is disabled"):
            await member.call(actors.sales, orders, [], protocol="http")
        assert not (await member.get_endpoint(actors.sales, orders)).run_as.enabled
    assert actors.query_engine.runs == []

    await accounts.update(actors.sales, reader, ServiceAccountUpdate(enabled=True))
    await nina.call(actors.sales, orders, [], protocol="http")


# --- Service accounts -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["olivia", "admin"])
async def test_owners_and_platform_admins_manage_service_accounts(
    actors: Actors, name: str
) -> None:
    accounts = actors.service_accounts(actors.users.get(name, LOCAL_PRINCIPAL))

    etl = (await accounts.create(actors.sales, ServiceAccountCreate(name="etl"))).short_id
    renamed = await accounts.update(actors.sales, etl, ServiceAccountUpdate(name="loader"))
    assert renamed.name == "loader"
    for enabled in (False, True):
        changed = await accounts.update(actors.sales, etl, ServiceAccountUpdate(enabled=enabled))
        assert (changed.name, changed.enabled) == ("loader", enabled)
    token = await accounts.create_token(actors.sales, etl, TokenCreate(name="ci"))
    await accounts.revoke_token(actors.sales, etl, token.id)
    [listed] = await accounts.list_tokens(actors.sales, etl)
    assert listed.revoked_at is not None
    await accounts.delete(actors.sales, etl)
    assert await accounts.list(actors.sales) == []


async def test_members_see_service_accounts_but_not_their_tokens(actors: Actors) -> None:
    owner = actors.service_accounts(actors.users["olivia"])
    etl = (await owner.create(actors.sales, ServiceAccountCreate(name="etl"))).short_id
    token = await owner.create_token(actors.sales, etl, TokenCreate(name="ci"))
    accounts = actors.service_accounts(actors.users["max"])

    assert [a.name for a in await accounts.list(actors.sales)] == ["etl"]
    assert (await accounts.get(actors.sales, etl)).name == "etl"
    for call in (
        accounts.create(actors.sales, ServiceAccountCreate(name="mine")),
        accounts.update(actors.sales, etl, ServiceAccountUpdate(name="mine")),
        accounts.update(actors.sales, etl, ServiceAccountUpdate(enabled=False)),
        accounts.delete(actors.sales, etl),
        accounts.list_tokens(actors.sales, etl),
        accounts.create_token(actors.sales, etl, TokenCreate(name="mine")),
        accounts.revoke_token(actors.sales, etl, token.id),
    ):
        with pytest.raises(ForbiddenError):
            await call

    outsider = actors.service_accounts(actors.users["nina"])
    for call in (outsider.list(actors.sales), outsider.get(actors.sales, etl)):
        with pytest.raises(NotFoundError):
            await call


# --- Members ----------------------------------------------------------------------------


async def test_members_see_who_is_in_the_project(actors: Actors) -> None:
    members = await actors.members(actors.users["max"]).list(actors.sales)

    assert {(m.email, m.role) for m in members} == {
        ("olivia@example.com", ProjectRole.OWNER),
        ("max@example.com", ProjectRole.MEMBER),
    }


async def test_owner_invites_someone_new(actors: Actors) -> None:
    added = await actors.members(actors.users["olivia"]).add(
        actors.sales, MemberAdd(email="New.Person@Example.com")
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
        await max_.add(actors.sales, MemberAdd(email="friend@example.com"))
    with pytest.raises(ForbiddenError):
        await max_.update(actors.sales, max_id, MemberUpdate(role=ProjectRole.OWNER))


async def test_adding_a_member_twice_is_a_conflict(actors: Actors) -> None:
    with pytest.raises(ConflictError):
        await actors.members(actors.users["olivia"]).add(
            actors.sales, MemberAdd(email="max@example.com")
        )


async def test_the_last_owner_stays(actors: Actors) -> None:
    olivia = actors.users["olivia"]
    assert olivia.user_id is not None
    members = actors.members(olivia)

    with pytest.raises(ConflictError, match="needs an owner"):
        await members.update(actors.sales, olivia.user_id, MemberUpdate(role=ProjectRole.MEMBER))
    with pytest.raises(ConflictError, match="needs an owner"):
        await members.remove(actors.sales, olivia.user_id)


async def test_owner_hands_over_and_leaves(actors: Actors) -> None:
    olivia, max_ = actors.users["olivia"], actors.users["max"]
    assert olivia.user_id is not None and max_.user_id is not None
    members = actors.members(olivia)

    await members.update(actors.sales, max_.user_id, MemberUpdate(role=ProjectRole.OWNER))
    await members.remove(actors.sales, olivia.user_id)

    assert await actors.projects(olivia).list() == []


# --- Users ------------------------------------------------------------------------------


async def test_only_platform_admins_manage_users(actors: Actors) -> None:
    with pytest.raises(ForbiddenError):
        await actors.users_of(actors.users["olivia"]).list()


# --- Grants -----------------------------------------------------------------------------


ALL_PEOPLE = prod_for({"kind": "all_people"})


async def close_prod(actors: Actors) -> None:
    """Takes away what all people have on catalog prod."""
    grants = actors.grants(LOCAL_PRINCIPAL)
    (grant,) = await grants.list(actors.sales)
    await grants.take(actors.sales, grant.short_id)


async def reads_prod(actors: Actors, principal: Principal) -> bool:
    """Whether they read catalog prod with a query."""
    try:
        await actors.queries(principal).run(actors.sales, SQL, 10)
    except QueryFailedError as exc:
        assert "prod.bronze.orders not found, or you have no access" in str(exc)
        return False
    return True


async def test_people_read_a_catalog_while_all_people_have_a_grant(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert await reads_prod(actors, max_)
    (prod,) = actors.catalog_server.catalogs
    # What a token issued by then lets them do.
    token = actors.catalog_server.signed_in(actors.query_engine.subjects[-1])
    token.read(prod, ("bronze",), "orders")

    await close_prod(actors)

    assert not await reads_prod(actors, max_)
    with pytest.raises(CatalogObjectNotFoundError):
        token.read(prod, ("bronze",), "orders")

    await actors.grants(actors.users["olivia"]).give(actors.sales, ALL_PEOPLE)

    assert await reads_prod(actors, max_)
    token.read(prod, ("bronze",), "orders")


async def test_who_reads_a_closed_catalog(actors: Actors, loader: str) -> None:
    ada = await actors.log_in("ada", ADMINS)
    account = await actors.session.scalar(select(User).where(User.short_id == loader))
    assert ada is not None and account is not None
    await close_prod(actors)

    assert await reads_prod(actors, actors.users["olivia"])
    # A platform admin, who is not a member of the project.
    assert await reads_prod(actors, principal_of(ada, ()))
    assert await reads_prod(actors, LOCAL_PRINCIPAL)
    assert not await reads_prod(actors, actors.users["max"])
    # Nor a service account, whose name no list of people has.
    assert not await reads_prod(actors, principal_of(account, ()))


async def test_who_is_given_access_reads_a_closed_catalog(actors: Actors, loader: str) -> None:
    max_ = actors.users["max"]
    account = await actors.session.scalar(select(User).where(User.short_id == loader))
    assert account is not None
    etl = principal_of(account, ())
    grants = actors.grants(actors.users["olivia"])
    await actors.members(LOCAL_PRINCIPAL).add(actors.sales, MemberAdd(email="nina@example.com"))
    await close_prod(actors)

    for principal, other, receiver in (
        (max_, etl, {"kind": "person", "user_id": max_.user_id}),
        (etl, max_, {"kind": "service_account", "id": loader}),
    ):
        for access in ("read", "write"):
            given = await grants.give(actors.sales, prod_for(receiver, access))
            assert await reads_prod(actors, principal)
            assert not await reads_prod(actors, other)
            assert not await reads_prod(actors, actors.users["nina"])
        await grants.take(actors.sales, given.short_id)
        assert not await reads_prod(actors, principal)


@pytest.mark.parametrize("while_down", [False, True])
async def test_who_returns_starts_without_the_grants_they_had(
    actors: Actors, while_down: bool
) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    members = actors.members(LOCAL_PRINCIPAL)
    await close_prod(actors)
    receiver = {"kind": "person", "user_id": max_.user_id}
    await actors.grants(LOCAL_PRINCIPAL).give(actors.sales, prod_for(receiver, "write"))
    assert await reads_prod(actors, max_)
    server = actors.catalog_server
    (prod,) = server.catalogs
    writer = server.signed_in(
        ProjectSubject(await project_id(actors, "Sales"), max_.user_id, Access.WRITE)
    )
    writer.create_table(prod, make_table(name="mine"))

    server.fail = while_down
    await members.remove(actors.sales, max_.user_id)
    await members.add(actors.sales, MemberAdd(email="max@example.com"))
    if while_down:
        server.fail = False
        with pytest.raises(LossWaitsError):
            await reads_prod(actors, max_)
        assert await apply_waiting(actors.session, server)

    assert not await reads_prod(actors, max_)
    with pytest.raises(CatalogObjectNotFoundError):
        writer.read(prod, ("bronze",), "mine")
    assert await actors.grants(LOCAL_PRINCIPAL).list(actors.sales) == []
    # All people's access is theirs again.
    await actors.grants(LOCAL_PRINCIPAL).give(actors.sales, ALL_PEOPLE)
    assert await reads_prod(actors, max_)


async def test_a_grant_given_after_a_return_survives_the_leaving(actors: Actors) -> None:
    """Both wait for the catalog server: it forgets who left, and then has what they got."""
    max_ = actors.users["max"]
    assert max_.user_id is not None
    members = actors.members(LOCAL_PRINCIPAL)
    await close_prod(actors)

    actors.catalog_server.fail = True
    await members.remove(actors.sales, max_.user_id)
    await members.add(actors.sales, MemberAdd(email="max@example.com"))
    receiver = {"kind": "person", "user_id": max_.user_id}
    await actors.grants(LOCAL_PRINCIPAL).give(actors.sales, prod_for(receiver))
    actors.catalog_server.fail = False

    assert await apply_waiting(actors.session, actors.catalog_server)
    assert await reads_prod(actors, max_)


async def test_leaving_one_project_changes_nothing_in_another(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    server, admin = actors.catalog_server, LOCAL_PRINCIPAL
    finance = await project_id(actors, "Finance")
    finance_ref = (await actors.session.get_one(Project, finance)).short_id
    books = await actors.catalogs(admin).create(
        finance_ref, CatalogCreate(sql_name="books", display_name="Books", all_people_read=False)
    )
    server.add_table(books.id, make_table(("ledger",)))
    await actors.members(admin).add(finance_ref, MemberAdd(email="max@example.com"))
    receiver = {"kind": "person", "user_id": max_.user_id}
    given = {"receiver": receiver, "object": {"catalog": "books"}, "access": "write"}
    await actors.grants(admin).give(finance_ref, GrantGive.model_validate(given))
    before = {s for s in server.subjects if str(finance) in s}

    await actors.members(admin).remove(actors.sales, max_.user_id)

    assert {s for s in server.subjects if str(finance) in s} == before
    token = server.signed_in(ProjectSubject(finance, max_.user_id, Access.WRITE))
    token.write(books.id, ("ledger",), "orders")
    assert subjects_with(actors, max_.user_id) == {s for s in before if str(max_.user_id) in s}


async def test_who_stops_being_an_owner_keeps_what_grants_give(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    members = actors.members(LOCAL_PRINCIPAL)
    await close_prod(actors)

    await members.update(actors.sales, max_.user_id, MemberUpdate(role=ProjectRole.OWNER))
    assert await reads_prod(actors, max_)
    await members.update(actors.sales, max_.user_id, MemberUpdate(role=ProjectRole.MEMBER))
    assert not await reads_prod(actors, max_)

    await actors.grants(LOCAL_PRINCIPAL).give(actors.sales, ALL_PEOPLE)
    assert await reads_prod(actors, max_)


async def project_id(actors: Actors, name: str) -> uuid.UUID:
    found = await actors.session.scalar(select(Project.id).where(Project.display_name == name))
    assert found is not None
    return found


def subjects_with(actors: Actors, user_id: uuid.UUID) -> set[str]:
    """The subjects of the person that the catalog server has."""
    return {s for s in actors.catalog_server.subjects if str(user_id) in s}


@pytest.mark.parametrize("while_down", [False, True])
@pytest.mark.parametrize("change", ["demoted", "removed"])
async def test_a_former_platform_admin_is_only_where_they_are_a_member(
    actors: Actors, change: str, while_down: bool
) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    users, server = actors.users_of(LOCAL_PRINCIPAL), actors.catalog_server
    sales = await project_id(actors, "Sales")
    await users.update(max_.user_id, UserUpdate(is_platform_admin=True))
    assert len(subjects_with(actors, max_.user_id)) == 3  # two projects, and the operator
    # Made with a debugging token.
    (prod,) = server.catalogs
    debugging = server.signed_in(f"user:{max_.user_id}")
    debugging.create_table(prod, make_table(name="mine"))

    server.fail = while_down
    if change == "demoted":
        await users.update(max_.user_id, UserUpdate(is_platform_admin=False))
    else:
        await users.delete(max_.user_id)
    server.fail = False
    if while_down:
        assert await apply_waiting(actors.session, server)

    member = str(ProjectSubject(sales, max_.user_id, Access.READ))
    assert subjects_with(actors, max_.user_id) == ({member} if change == "demoted" else set())
    with pytest.raises(CatalogObjectNotFoundError):
        debugging.read(prod, ("bronze",), "mine")


async def test_a_platform_admin_who_leaves_a_project_still_reads_it(actors: Actors) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    users = actors.users_of(LOCAL_PRINCIPAL)
    await users.update(max_.user_id, UserUpdate(is_platform_admin=True))
    admin = await actors.log_in("max")
    assert admin is not None

    await actors.members(LOCAL_PRINCIPAL).remove(actors.sales, max_.user_id)

    assert await reads_prod(actors, principal_of(admin, ()))


async def test_who_stops_being_a_platform_admin_reads_no_other_project(actors: Actors) -> None:
    nina = actors.users["nina"]
    assert nina.user_id is not None
    (prod,) = actors.catalog_server.catalogs
    project = await actors.session.scalar(
        select(Project.id).where(Project.short_id == actors.sales)
    )
    assert project is not None
    token = actors.catalog_server.signed_in(ProjectSubject(project, nina.user_id, Access.READ))
    users = actors.users_of(LOCAL_PRINCIPAL)

    await users.update(nina.user_id, UserUpdate(is_platform_admin=True))
    token.read(prod, ("bronze",), "orders")

    await users.update(nina.user_id, UserUpdate(is_platform_admin=False))
    with pytest.raises(CatalogObjectNotFoundError):
        token.read(prod, ("bronze",), "orders")


async def test_all_people_follows_the_members(actors: Actors) -> None:
    nina = actors.users["nina"]
    max_ = actors.users["max"]
    assert nina.user_id is not None and max_.user_id is not None
    members = actors.members(LOCAL_PRINCIPAL)

    await members.add(actors.sales, MemberAdd(email="nina@example.com"))
    assert await reads_prod(actors, nina)

    await members.remove(actors.sales, nina.user_id)
    token = actors.catalog_server.signed_in(actors.query_engine.subjects[-1])
    (prod,) = actors.catalog_server.catalogs
    with pytest.raises(CatalogObjectNotFoundError):
        token.read(prod, ("bronze",), "orders")

    assert await reads_prod(actors, max_)
    token = actors.catalog_server.signed_in(actors.query_engine.subjects[-1])
    await actors.users_of(LOCAL_PRINCIPAL).delete(max_.user_id)
    with pytest.raises(CatalogObjectNotFoundError):
        token.read(prod, ("bronze",), "orders")


async def test_only_owners_see_and_change_grants(actors: Actors, loader: str) -> None:
    account = await actors.session.scalar(select(User).where(User.short_id == loader))
    assert account is not None
    (grant,) = await actors.grants(actors.users["olivia"]).list(actors.sales)

    refused = (
        (actors.users["max"], ForbiddenError),
        (principal_of(account, ()), ForbiddenError),
        (actors.users["nina"], NotFoundError),
    )
    for principal, error in refused:
        grants = actors.grants(principal)
        for call in (
            lambda grants=grants: grants.list(actors.sales),
            lambda grants=grants: grants.give(actors.sales, ALL_PEOPLE),
            lambda grants=grants: grants.take(actors.sales, grant.short_id),
        ):
            with pytest.raises(error):
                await call()

    assert await actors.grants(LOCAL_PRINCIPAL).list(actors.sales) == [grant]


async def test_a_change_of_people_is_applied_later_when_the_catalog_server_fails(
    actors: Actors,
) -> None:
    max_ = actors.users["max"]
    assert max_.user_id is not None
    user_id = max_.user_id
    server = actors.catalog_server
    members = actors.members(LOCAL_PRINCIPAL)
    project = await actors.session.scalar(
        select(Project.id).where(Project.short_id == actors.sales)
    )
    assert project is not None
    await close_prod(actors)

    async def fails(change: Coroutine[Any, Any, object]) -> None:
        # The first role is changed by then.
        server.fail_once_at = owners(project)
        before = server.role_members[owners(project)]
        await change
        assert server.role_members[owners(project)] == before

    def of(role: SubjectRole) -> set[UUID | None]:
        return {subject.user_id for subject in server.role_members[role]}

    await fails(members.add(actors.sales, MemberAdd(email="new@example.com")))
    # Nobody waits for access that is only given.
    assert not await reads_prod(actors, max_)
    assert await apply_waiting(actors.session, server)
    assert len(of(all_people(project))) == 3

    await fails(members.update(actors.sales, user_id, MemberUpdate(role=ProjectRole.OWNER)))
    assert not await reads_prod(actors, max_)
    assert await apply_waiting(actors.session, server)
    assert await reads_prod(actors, max_)

    # They still read it on the catalog server, so they get no token.
    await fails(members.update(actors.sales, user_id, MemberUpdate(role=ProjectRole.MEMBER)))
    with pytest.raises(LossWaitsError, match="Your access was reduced"):
        await reads_prod(actors, max_)
    assert await reads_prod(actors, actors.users["olivia"])
    assert await apply_waiting(actors.session, server)
    assert not await reads_prod(actors, max_)

    # Also not when they come back before.
    await fails(members.remove(actors.sales, user_id))
    await fails(members.add(actors.sales, MemberAdd(email="max@example.com")))
    with pytest.raises(LossWaitsError):
        await reads_prod(actors, max_)
    assert await apply_waiting(actors.session, server)
    assert not await reads_prod(actors, max_)

    await fails(actors.users_of(LOCAL_PRINCIPAL).delete(user_id))
    assert await apply_waiting(actors.session, server)
    assert user_id not in of(all_people(project)) | of(owners(project))


async def test_everyone_in_all_people_waits_for_what_it_loses(actors: Actors) -> None:
    nina = actors.users["nina"]
    assert nina.user_id is not None
    # A platform admin outside the project is not in the group.
    await actors.users_of(LOCAL_PRINCIPAL).update(nina.user_id, UserUpdate(is_platform_admin=True))
    admin = await actors.log_in("nina")
    assert admin is not None
    actors.catalog_server.fail = True
    await close_prod(actors)
    actors.catalog_server.fail = False

    for name in ("max", "olivia"):
        with pytest.raises(LossWaitsError):
            await reads_prod(actors, actors.users[name])
    for principal in (LOCAL_PRINCIPAL, principal_of(admin, ())):
        assert await reads_prod(actors, principal)

    assert await apply_waiting(actors.session, actors.catalog_server)
    assert not await reads_prod(actors, actors.users["max"])
    assert await reads_prod(actors, actors.users["olivia"])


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


async def test_the_admin_role_is_applied_later_when_the_catalog_server_fails(
    actors: Actors,
) -> None:
    users = actors.users_of(LOCAL_PRINCIPAL)
    nina = actors.users["nina"]
    assert nina.user_id is not None
    await actors.members(LOCAL_PRINCIPAL).add(actors.sales, MemberAdd(email="nina@example.com"))
    server, subject = actors.catalog_server, f"user:{nina.user_id}"

    server.fail = True
    await users.update(nina.user_id, UserUpdate(is_platform_admin=True))
    server.fail = False
    # They lose nothing by it.
    assert await reads_prod(actors, nina)
    assert await apply_waiting(actors.session, server)
    assert server.operator_subjects == {subject}

    server.fail = True
    await users.update(nina.user_id, UserUpdate(is_platform_admin=False))
    server.fail = False
    # They read every project until it is applied, so no token in any.
    with pytest.raises(LossWaitsError):
        await reads_prod(actors, nina)
    assert await reads_prod(actors, actors.users["max"])
    assert await apply_waiting(actors.session, server)
    assert server.operator_subjects == set()
    assert await reads_prod(actors, nina)


async def test_admins_cannot_lock_themselves_out(actors: Actors) -> None:
    admin_user = await actors.log_in("ada", ADMINS)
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

    members = await actors.members(LOCAL_PRINCIPAL).list(actors.sales)
    assert [m.email for m in members] == ["olivia@example.com"]


# --- Admission --------------------------------------------------------------------------


async def test_admission_binds_a_registered_email(
    session: AsyncSession, applier: AccessApplier
) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    user = await admit(session, identity("pat"), frozenset(), applier)

    assert user is not None
    assert (user.issuer, user.subject, user.display_name) == (ISSUER, "sub-pat", "Pat")


async def test_admission_needs_a_verified_email(
    session: AsyncSession, applier: AccessApplier
) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    assert await admit(session, identity("pat", verified=False), frozenset(), applier) is None


async def test_admission_creates_configured_platform_admins(
    session: AsyncSession, applier: AccessApplier
) -> None:
    user = await admit(session, identity("ada"), frozenset({"ada@example.com"}), applier)

    assert user is not None
    assert user.is_platform_admin


async def test_admission_promotes_but_never_demotes(
    session: AsyncSession, applier: AccessApplier
) -> None:
    session.add(User(email="pat@example.com"))
    await session.commit()

    promoted = await admit(session, identity("pat"), frozenset({"pat@example.com"}), applier)
    again = await admit(session, identity("pat"), frozenset(), applier)

    assert promoted is not None and again is not None
    assert again.is_platform_admin


async def test_a_promoted_admin_reads_every_project_once_the_catalog_server_is_up(
    actors: Actors,
) -> None:
    actors.catalog_server.fail = True
    ada = await actors.log_in("ada", ADMINS)

    # They are in: the first admin logs in before it is up.
    assert ada is not None and ada.is_platform_admin

    actors.catalog_server.fail = False
    assert not await reads_prod(actors, principal_of(ada, ()))
    assert await apply_waiting(actors.session, actors.catalog_server)
    assert await reads_prod(actors, principal_of(ada, ()))
