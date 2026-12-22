"""Grants on Lakekeeper: the client against a fake of its assignments API, and the
reapplying at start against the in-memory catalog server."""

import json
import uuid

import anyio
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.lakekeeper.grants import reapply
from control_plane.ports import CatalogServerError
from control_plane.projects.models import Project
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

CATALOG = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2df4")
PROJECT = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2d00")
READER = f"oidc~catalog:{CATALOG}:reader"
WRITER = f"oidc~catalog:{CATALOG}:writer"
STORAGE = S3Storage("http://rustfs:9000", "us-east-1", "key", "secret")


class FakeAssignments:
    """Lakekeeper's assignments endpoints, as strict as Lakekeeper: writing a tuple that
    exists is a 409, deleting one that does not is a 404."""

    def __init__(self) -> None:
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
def lakekeeper() -> FakeAssignments:
    return FakeAssignments()


@pytest.fixture
async def client(lakekeeper: FakeAssignments) -> LakekeeperClient:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(lakekeeper.handle)
    )
    return LakekeeperClient(http, STORAGE)


def warehouse(lakekeeper: FakeAssignments) -> set[tuple[str, str]]:
    return lakekeeper.tuples[f"/management/v1/permissions/warehouse/{CATALOG}/assignments"]


async def test_reader_reads_and_writer_also_creates_and_changes(
    client: LakekeeperClient, lakekeeper: FakeAssignments
) -> None:
    await client.grant_catalog(CATALOG, f"catalog:{CATALOG}:reader", f"catalog:{CATALOG}:writer")

    assert warehouse(lakekeeper) == {
        ("select", READER),
        ("select", WRITER),
        ("write", WRITER),
        ("create", WRITER),
        ("modify", WRITER),
    }
    # Registered before their first request, so parallel first requests do not race.
    assert lakekeeper.users == {READER: "application", WRITER: "application"}


async def test_granting_again_writes_nothing(
    client: LakekeeperClient, lakekeeper: FakeAssignments
) -> None:
    for _ in range(2):
        await client.grant_catalog(
            CATALOG, f"catalog:{CATALOG}:reader", f"catalog:{CATALOG}:writer"
        )

    # One for the reader and one for the writer.
    assert lakekeeper.posts == 2


async def test_granting_repairs_and_keeps_other_users(
    client: LakekeeperClient, lakekeeper: FakeAssignments
) -> None:
    # Half done before, a grant from an older list, and an admin's own grant.
    lakekeeper.tuples[f"/management/v1/permissions/warehouse/{CATALOG}/assignments"] = {
        ("select", READER),
        ("ownership", READER),
        ("select", "oidc~user:ada"),
    }

    await client.grant_catalog(CATALOG, f"catalog:{CATALOG}:reader", f"catalog:{CATALOG}:writer")

    tuples = warehouse(lakekeeper)
    assert ("ownership", READER) not in tuples
    assert ("select", "oidc~user:ada") in tuples
    assert {("select", READER), ("modify", WRITER)} <= tuples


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
    lakekeeper: FakeAssignments,
    kind: str,
    access: Access,
    assignments: set[str],
    user_type: str,
) -> None:
    who = subject(kind, access)

    for _ in range(2):
        await client.grant_subject(CATALOG, who)

    assert warehouse(lakekeeper) == {(name, f"oidc~{who}") for name in assignments}
    assert lakekeeper.users == {f"oidc~{who}": user_type}
    assert lakekeeper.posts == 1


@pytest.mark.parametrize("refusal", [409, 503])
async def test_two_first_uses_at_the_same_time_both_succeed(
    lakekeeper: FakeAssignments, refusal: int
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
    lakekeeper: FakeAssignments,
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
    client: LakekeeperClient, lakekeeper: FakeAssignments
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


async def test_lakekeeper_refusing_is_an_error(lakekeeper: FakeAssignments) -> None:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(403, json={"error": {"message": "forbidden"}})
        ),
    )

    with pytest.raises(CatalogServerError, match="403: forbidden"):
        await LakekeeperClient(http, STORAGE).set_operator("user:ada", True)


async def test_reapply_grants_active_catalogs_and_syncs_admins(
    session: AsyncSession, catalog_server: FakeCatalogServer
) -> None:
    project = Project(display_name="Sales")
    session.add(project)
    await session.flush()
    active = Catalog(project_id=project.id, sql_name="prod", display_name="P", bucket="b1")
    active.status = CatalogStatus.ACTIVE
    failed = Catalog(project_id=project.id, sql_name="lab", display_name="L", bucket="b2")
    failed.status = CatalogStatus.FAILED
    admin = User(email="ada@example.com", is_platform_admin=True)
    member = User(email="max@example.com")
    session.add_all([active, failed, admin, member])
    await session.commit()
    catalog_server.catalogs = {active.id: "b1"}
    # A former admin, and the control plane, which is no admin of Ternakdata.
    catalog_server.operator_subjects = {"ternakdata", f"user:{member.id}"}

    await reapply(lambda: _session_context(session), catalog_server)

    assert set(catalog_server.grants) == {active.id}
    assert catalog_server.operator_subjects == {"ternakdata", f"user:{admin.id}"}


class _session_context:
    """The test's session, as `open_db` would give one."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def __aenter__(self) -> AsyncSession:
        return self.session

    async def __aexit__(self, *exc: object) -> None:
        return None
