"""Access on Lakekeeper: the client against a fake of its management API, and the
reapplying at start against the in-memory catalog server."""

import json
import uuid

import anyio
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.lakekeeper.grants import reapply
from control_plane.ports import CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, FakeObjectStorage, FakeRunOutputStorage

pytestmark = pytest.mark.anyio

CATALOG = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2df4")
PROJECT = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2d00")
STORAGE = S3Storage("http://rustfs:9000", "us-east-1", "key", "secret")


class FakeManagementApi:
    """Lakekeeper's endpoints for warehouses, users and access, as strict as Lakekeeper:
    writing a tuple that exists is a 409, deleting one that does not is a 404; creating a
    warehouse again is a 400, and one that is missing gets no managed access (403)."""

    def __init__(self) -> None:
        self.warehouses: dict[str, bool] = {}  # id → whether its access is managed
        self.refuse_managed_access = False
        self.tuples: dict[str, set[tuple[str, str]]] = {}
        self.users: dict[str, str] = {}  # id → user type
        self.posts = 0

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/management/v1/user":
            user = json.loads(request.content)
            assert user["update-if-exists"] is True
            created = user["id"] not in self.users
            self.users[user["id"]] = user["user-type"]
            return httpx.Response(201 if created else 200, json=user)
        if path == "/management/v1/warehouse":
            warehouse_id = json.loads(request.content)["warehouse-id"]
            if warehouse_id in self.warehouses:
                return httpx.Response(400, json={"error": {"message": "overlaps"}})
            self.warehouses[warehouse_id] = False
            return httpx.Response(201, json={"warehouse-id": warehouse_id})
        if path.startswith("/management/v1/warehouse/"):
            found = path.rsplit("/", 1)[1] in self.warehouses
            return httpx.Response(200 if found else 404, json={})
        if path.endswith("/managed-access"):
            warehouse_id = path.split("/")[-2]
            if self.refuse_managed_access:
                return httpx.Response(503, json={"error": {"message": "unavailable"}})
            if warehouse_id not in self.warehouses:
                return httpx.Response(403, json={"error": {"message": "unauthorized"}})
            self.warehouses[warehouse_id] = json.loads(request.content)["managed-access"]
            return httpx.Response(200)
        assert path.endswith("/assignments"), path
        tuples = self.tuples.setdefault(path, set())
        if request.method == "GET":
            body = [{"type": kind, "user": user} for kind, user in sorted(tuples)]
            return httpx.Response(200, json={"assignments": body})
        self.posts += 1
        update = json.loads(request.content)
        writes = {(a["type"], a["user"]) for a in update.get("writes", [])}
        deletes = {(a["type"], a["user"]) for a in update.get("deletes", [])}
        if writes & tuples:
            return httpx.Response(409, json={"error": {"message": "already exists"}})
        if deletes - tuples:
            return httpx.Response(404, json={"error": {"message": "does not exist"}})
        tuples |= writes
        tuples -= deletes
        return httpx.Response(204)


@pytest.fixture
def lakekeeper() -> FakeManagementApi:
    return FakeManagementApi()


@pytest.fixture
async def client(lakekeeper: FakeManagementApi) -> LakekeeperClient:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(lakekeeper.handle)
    )
    return LakekeeperClient(http, STORAGE)


def warehouse(lakekeeper: FakeManagementApi) -> set[tuple[str, str]]:
    return lakekeeper.tuples[f"/management/v1/permissions/warehouse/{CATALOG}/assignments"]


def subject(kind: str, access: Access = Access.READ) -> ProjectSubject:
    return ProjectSubject(PROJECT, uuid.uuid7(), access, is_service_account=kind == "sa")


@pytest.mark.parametrize(
    ("kind", "access", "assignments", "user_type"),
    [
        ("user", Access.READ, {"select"}, "human"),
        ("sa", Access.READ, {"select"}, "application"),
        ("sa", Access.WRITE, {"select", "write", "create", "modify"}, "application"),
    ],
)
async def test_a_subject_gets_what_its_access_says(
    client: LakekeeperClient,
    lakekeeper: FakeManagementApi,
    kind: str,
    access: Access,
    assignments: set[str],
    user_type: str,
) -> None:
    who = subject(kind, access)

    for _ in range(2):
        await client.grant_subject(CATALOG, who)

    assert warehouse(lakekeeper) == {(name, f"oidc~{who}") for name in assignments}
    # Registered before their first request, so parallel first requests do not race.
    assert lakekeeper.users == {f"oidc~{who}": user_type}
    assert lakekeeper.posts == 1


async def test_granting_repairs_and_keeps_other_users(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    who = subject("sa", Access.WRITE)
    # Half done before, a grant from an older list, and an admin's own grant.
    lakekeeper.tuples[f"/management/v1/permissions/warehouse/{CATALOG}/assignments"] = {
        ("select", f"oidc~{who}"),
        ("ownership", f"oidc~{who}"),
        ("select", "oidc~user:ada"),
    }

    await client.grant_subject(CATALOG, who)

    assert warehouse(lakekeeper) == {
        ("select", "oidc~user:ada"),
        *((name, f"oidc~{who}") for name in ("select", "write", "create", "modify")),
    }


@pytest.mark.parametrize("refusal", [409, 503])
async def test_two_first_uses_at_the_same_time_both_succeed(
    lakekeeper: FakeManagementApi, refusal: int
) -> None:
    """The second one to write is refused: with 409 after the first one's write, with 503
    during it."""
    asked = 0
    both_asked = anyio.Event()

    async def handle(request: httpx.Request) -> httpx.Response:
        """Answers what is assigned only once both asked, so both go on to write it."""
        nonlocal asked
        response = lakekeeper.handle(request)
        if request.method == "GET":
            asked += 1
            if asked == 2:
                both_asked.set()
            await both_asked.wait()
        if response.status_code == 409:
            return httpx.Response(refusal, json={"error": {"message": "refused"}})
        return response

    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(handle)
    )
    client, who = LakekeeperClient(http, STORAGE), subject("user")

    async with anyio.create_task_group() as uses:
        uses.start_soon(client.grant_subject, CATALOG, who)
        uses.start_soon(client.grant_subject, CATALOG, who)

    assert warehouse(lakekeeper) == {("select", f"oidc~{who}")}
    # Both wrote, one was refused, looked again and found it done.
    assert (lakekeeper.posts, asked) == (2, 3)


async def test_a_grant_fails_when_the_catalog_server_stays_unavailable(
    lakekeeper: FakeManagementApi,
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/assignments"):
            return httpx.Response(503, json={"error": {"message": "unavailable"}})
        return lakekeeper.handle(request)

    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(handle)
    )

    with pytest.raises(CatalogServerError, match="unavailable"):
        await LakekeeperClient(http, STORAGE).grant_subject(CATALOG, subject("user"))


async def test_operators_come_and_go_and_leave_the_control_plane(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    lakekeeper.tuples["/management/v1/permissions/server/assignments"] = {
        ("operator", "oidc~ternakdata")
    }

    for _ in range(2):
        await client.set_operator("user:ada", True)
    assert await client.operators() == {"ternakdata", "user:ada"}
    assert lakekeeper.users == {"oidc~user:ada": "human"}

    for _ in range(2):
        await client.set_operator("user:ada", False)
    assert await client.operators() == {"ternakdata"}


async def test_lakekeeper_refusing_is_an_error(lakekeeper: FakeManagementApi) -> None:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(403, json={"error": {"message": "forbidden"}})
        ),
    )

    with pytest.raises(CatalogServerError, match="403: forbidden"):
        await LakekeeperClient(http, STORAGE).set_operator("user:ada", True)


async def test_a_catalog_has_managed_access(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    for _ in range(2):
        await client.create_catalog(PROJECT, CATALOG, "prod", "b1")

    assert lakekeeper.warehouses == {str(CATALOG): True}


async def test_a_catalog_is_active_only_with_managed_access(
    session: AsyncSession, client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    project = Project(display_name="Sales", status=ProjectStatus.ACTIVE)
    session.add(project)
    await session.commit()
    catalogs = CatalogService(
        session, client, FakeObjectStorage(), FakeRunOutputStorage(), LOCAL_PRINCIPAL
    )
    lakekeeper.refuse_managed_access = True

    catalog = await catalogs.create(
        project.short_id, CatalogCreate(sql_name="prod", display_name="Production")
    )

    # The warehouse is there already, but anyone who owns a table could share it.
    assert lakekeeper.warehouses == {str(catalog.id): False}
    assert catalog.status == CatalogStatus.FAILED
    assert catalog.status_message == "Lakekeeper returned 503: unavailable"

    lakekeeper.refuse_managed_access = False
    retried = await catalogs.retry(project.short_id, "prod")

    assert retried.status == CatalogStatus.ACTIVE
    assert lakekeeper.warehouses == {str(catalog.id): True}


async def test_reapply_syncs_platform_admins_only(
    session: AsyncSession, catalog_server: FakeCatalogServer
) -> None:
    project = Project(display_name="Sales")
    session.add(project)
    await session.flush()
    catalog = Catalog(project_id=project.id, sql_name="prod", display_name="P", bucket="b1")
    catalog.status = CatalogStatus.ACTIVE
    admin = User(email="ada@example.com", is_platform_admin=True)
    member = User(email="max@example.com")
    session.add_all([catalog, admin, member])
    await session.commit()
    catalog_server.catalogs = {catalog.id: "b1"}
    # A former admin, and the control plane, which is no admin of Ternakdata.
    catalog_server.operator_subjects = {"ternakdata", f"user:{member.id}"}

    await reapply(lambda: _session_context(session), catalog_server)

    assert catalog_server.operator_subjects == {"ternakdata", f"user:{admin.id}"}
    assert catalog_server.subject_grants == []


class _session_context:
    """The test's session, as `open_db` would give one."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def __aenter__(self) -> AsyncSession:
        return self.session

    async def __aexit__(self, *exc: object) -> None:
        return None
