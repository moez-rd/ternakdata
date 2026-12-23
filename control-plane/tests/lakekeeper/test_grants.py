"""Access on Lakekeeper: the client against a fake of its management API."""

import json
import uuid

import anyio
import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.models import CatalogStatus
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.grants.applier import AccessApplier
from control_plane.issuer.subjects import (
    Access,
    ProjectSubject,
    SubjectRole,
    all_people,
    group_roles,
    owners,
)
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.ports import CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from tests.conftest import FakeObjectStorage, FakeRunOutputStorage

pytestmark = pytest.mark.anyio

CATALOG = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2df4")
PROJECT = uuid.UUID("01a269b3-94d8-7598-a7c6-ce5bc05f2d00")
STORAGE = S3Storage("http://rustfs:9000", "us-east-1", "key", "secret")


class FakeManagementApi:
    """Lakekeeper's endpoints for projects, warehouses, users, roles and access, as strict as
    Lakekeeper: writing a tuple that exists is a 409, deleting one that does not is a 404;
    creating a warehouse again is a 400, and one that is missing gets no managed access (403).
    The access of what is gone is a 403 too.
    A project keeps its roles, and is kept while it has some (409). Role members are the
    exception: adding and removing them again is no error."""

    PAGE = 100

    def __init__(self) -> None:
        self.projects: set[str] = {str(PROJECT)}
        self.warehouses: dict[str, bool] = {}  # id → whether its access is managed
        self.refuse_managed_access = False
        # path in the catalog API → its answer: namespaces, tables and views
        self.objects: dict[str, dict[str, object]] = {}
        self.gone: set[str] = set()  # the places that nothing has any more
        # path → (type, "user" or "role", its id)
        self.tuples: dict[str, set[tuple[str, str, str]]] = {}
        self.users: dict[str, str] = {}  # id → user type
        self.roles: dict[str, dict[str, str]] = {}  # id → its project, provider, source, name
        self.members: dict[str, list[str]] = {}  # role id → user ids, oldest first
        self.posts = 0  # to assignments
        self.member_changes: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.startswith("/catalog/v1/"):
            assert request.method == "GET"
            # With the separator of nested namespaces, which .path would decode.
            name = request.url.raw_path.decode().removeprefix("/catalog/v1/").lower()
            if name not in self.objects:
                return _refused(404, "does not exist")
            return httpx.Response(200, json=self.objects[name])
        if path == "/management/v1/user":
            if request.method == "GET":
                found = [{"id": user_id, "name": user_id} for user_id in self.users]
                return self._page(request, "users", found)
            user = json.loads(request.content)
            assert user["update-if-exists"] is True
            created = user["id"] not in self.users
            self.users[user["id"]] = user["user-type"]
            return httpx.Response(201 if created else 200, json=user)
        if path.startswith("/management/v1/user/"):
            assert request.method == "DELETE"
            user_id = path.removeprefix("/management/v1/user/")
            if self.users.pop(user_id, None) is None:
                return _refused(404, "does not exist")
            for tuples in self.tuples.values():
                tuples -= {held for held in tuples if held[1:] == ("user", user_id)}
            for members in self.members.values():
                if user_id in members:
                    members.remove(user_id)
            return httpx.Response(204)
        if path == "/management/v1/project":
            return self._project(request)
        if path.startswith("/management/v1/role"):
            return self._role(request)
        if path == "/management/v1/warehouse":
            warehouse_id = json.loads(request.content)["warehouse-id"]
            if warehouse_id in self.warehouses:
                return _refused(400, "overlaps")
            self.warehouses[warehouse_id] = False
            return httpx.Response(201, json={"warehouse-id": warehouse_id})
        if path.startswith("/management/v1/warehouse/"):
            found = path.rsplit("/", 1)[1] in self.warehouses
            return httpx.Response(200 if found else 404, json={})
        if path.endswith("/managed-access"):
            warehouse_id = path.split("/")[-2]
            if self.refuse_managed_access:
                return _refused(503, "unavailable")
            if warehouse_id not in self.warehouses:
                return _refused(403, "unauthorized")
            self.warehouses[warehouse_id] = json.loads(request.content)["managed-access"]
            return httpx.Response(200)
        if path.startswith("/management/v1/permissions/warehouse/") and path.count("/") == 5:
            managed = self.warehouses.get(path.rsplit("/", 1)[1])
            if managed is None:
                return _refused(403, "Unauthorized for action `can_get_metadata`")
            return httpx.Response(200, json={"managed-access": managed})
        assert path.endswith("/assignments"), path
        place = path.removeprefix("/management/v1/permissions/").removesuffix("/assignments")
        if place in self.gone:
            return _refused(403, "Unauthorized for action `can_read_assignments`")
        tuples = self.tuples.setdefault(path, set())
        if request.method == "GET" and place.startswith("role/"):
            members = self.members[place.removeprefix("role/")]
            tuples = tuples | {("assignee", "user", user) for user in members}
        if request.method == "GET":
            body = [{"type": kind, holder: who} for kind, holder, who in sorted(tuples)]
            return httpx.Response(200, json={"assignments": body})
        self.posts += 1
        update = json.loads(request.content)
        writes = {_tuple(item) for item in update.get("writes", [])}
        deletes = {_tuple(item) for item in update.get("deletes", [])}
        if len(writes) + len(deletes) > 100:
            return _refused(503, "unavailable")
        if writes & tuples:
            return _refused(409, "already exists")
        if deletes - tuples:
            return _refused(404, "does not exist")
        tuples |= writes
        tuples -= deletes
        return httpx.Response(204)

    def _project(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "DELETE"
        project = request.headers["x-project-id"]
        if any(role["project"] == project for role in self.roles.values()):
            return _refused(409, "Project is not empty")
        if project not in self.projects:
            return _refused(404, "does not exist")
        self.projects.discard(project)
        return httpx.Response(204)

    def _role(self, request: httpx.Request) -> httpx.Response:
        project = request.headers["x-project-id"]
        match request.url.path.removeprefix("/management/v1/role").split("/")[1:]:
            case []:
                if project not in self.projects:
                    return _refused(403, "forbidden on project")
                if request.method == "GET":
                    return self._list_roles(request, project)
                return self._create_role(json.loads(request.content), project)
            case [role_id, *rest]:
                if role_id not in self.roles or self.roles[role_id]["project"] != project:
                    return _refused(404, "role does not exist")
                if not rest:
                    assert request.method == "DELETE"
                    del self.roles[role_id], self.members[role_id]
                    for tuples in self.tuples.values():
                        tuples -= {held for held in tuples if held[1:] == ("role", role_id)}
                    return httpx.Response(204)
                return self._role_members(request, role_id, rest)
        raise AssertionError(request.url)

    def _list_roles(self, request: httpx.Request, project: str) -> httpx.Response:
        asked = request.url.params
        found = [
            {
                "id": role_id,
                "name": role["name"],
                "provider-id": role["provider"],
                "source-id": role["source"],
            }
            for role_id, role in self.roles.items()
            if role["project"] == project
            and asked.get("sourceIds") in (None, role["source"])
            and asked.get("providerIds") in (None, role["provider"])
        ]
        return self._page(request, "roles", found)

    def _create_role(self, body: dict[str, str], project: str) -> httpx.Response:
        role = {
            "project": project,
            "provider": body["provider-id"],
            "source": body["source-id"],
            "name": body["name"],
        }
        for other in self.roles.values():
            if other["project"] == project and (
                other["name"] == role["name"] or other["source"] == role["source"]
            ):
                return _refused(409, "already exists in the specified project")
        role_id = str(uuid.uuid7())
        self.roles[role_id] = role
        self.members[role_id] = []
        return httpx.Response(201, json={"id": role_id})

    def _role_members(
        self, request: httpx.Request, role_id: str, rest: list[str]
    ) -> httpx.Response:
        members = self.members[role_id]
        if request.method == "GET":
            found = [{"type": "user", "id": user, "name": user} for user in members]
            return self._page(request, "members", found)
        if request.method == "POST":
            asked = json.loads(request.content)["members"]
            assert asked
            for member in asked:
                assert member["type"] == "user"
                assert member["id"] in self.users, "registered before it is a member"
                if member["id"] not in members:
                    members.append(member["id"])
                self.member_changes.append(f"+{member['id']}")
            return httpx.Response(200, json={"members": asked})
        _, kind, user = rest
        assert (request.method, kind) == ("DELETE", "user")
        if user in members:
            members.remove(user)
        self.member_changes.append(f"-{user}")
        return httpx.Response(204)

    def _page(
        self, request: httpx.Request, key: str, found: list[dict[str, str]]
    ) -> httpx.Response:
        """At most PAGE of them. As in Lakekeeper, a page may name a next one that is empty."""
        start = int(request.url.params.get("pageToken", 0))
        page = found[start : start + self.PAGE]
        following = str(start + len(page)) if page else None
        return httpx.Response(200, json={key: page, "next-page-token": following})


def _refused(status: int, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": message}})


def _tuple(item: dict[str, str]) -> tuple[str, str, str]:
    (holder,) = item.keys() - {"type"}
    return item["type"], holder, item[holder]


@pytest.fixture
def lakekeeper() -> FakeManagementApi:
    return FakeManagementApi()


@pytest.fixture
async def client(lakekeeper: FakeManagementApi) -> LakekeeperClient:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(lakekeeper.handle)
    )
    return LakekeeperClient(http, STORAGE)


PROD = f"warehouse/{CATALOG}"
ASSIGNMENTS = f"/management/v1/permissions/{PROD}/assignments"


def warehouse(lakekeeper: FakeManagementApi) -> set[tuple[str, str]]:
    """The (type, user) pairs assigned on the catalog."""
    return {(kind, who) for kind, holder, who in lakekeeper.tuples[ASSIGNMENTS] if holder == "user"}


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
        await client.set_access(PROD, {who: who.access})

    assert warehouse(lakekeeper) == {(name, f"oidc~{who}") for name in assignments}
    # Registered before their first request, so parallel first requests do not race.
    assert lakekeeper.users == {f"oidc~{who}": user_type}
    assert lakekeeper.posts == 1


async def test_access_is_exactly_what_is_asked_for(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    writer, reader = subject("sa", Access.WRITE), subject("sa", Access.WRITE)
    left, managers = subject("user"), owners(PROJECT)
    control_plane = {("ownership", "user", "oidc~ternakdata")}
    lakekeeper.tuples[ASSIGNMENTS] = control_plane | {
        # Given by hand: to someone of another project, to a platform admin, who has every
        # right without it, and to one who is no user in Lakekeeper.
        ("select", "user", f"oidc~{ProjectSubject(uuid.uuid7(), uuid.uuid7(), Access.READ)}"),
        ("ownership", "user", "oidc~user:ada"),
        ("manage_grants", "user", "oidc~ghost"),
        # Half done before, a grant from an older list, more than it has now, and who left.
        ("select", "user", f"oidc~{writer}"),
        ("ownership", "user", f"oidc~{writer}"),
        *((name, "user", f"oidc~{reader}") for name in ("select", "write", "create", "modify")),
        ("select", "user", f"oidc~{left}"),
        ("select", "role", str(uuid.uuid7())),
    }

    for _ in range(2):
        await client.set_access(
            PROD,
            {writer: Access.WRITE, reader: Access.READ, managers: Access.READ},
        )

    assert lakekeeper.tuples[ASSIGNMENTS] == control_plane | {
        *((name, "user", f"oidc~{writer}") for name in ("select", "write", "create", "modify")),
        ("select", "user", f"oidc~{reader}"),
        ("select", "role", role_of(lakekeeper, managers)),
    }
    assert lakekeeper.posts == 1

    await client.set_access(PROD, {})
    assert lakekeeper.tuples[ASSIGNMENTS] == control_plane


TABLE = f"warehouse/{CATALOG}/table/7a"


@pytest.mark.parametrize(
    ("place", "gets"),
    [
        ("namespace/5c", {"select", "write", "create", "modify"}),
        # Nothing can be created in these: Lakekeeper knows no such assignment there.
        (TABLE, {"select", "write", "modify"}),
        (f"warehouse/{CATALOG}/view/9e", {"select", "write", "modify"}),
    ],
)
async def test_access_to_an_object_in_a_catalog(
    client: LakekeeperClient, lakekeeper: FakeManagementApi, place: str, gets: set[str]
) -> None:
    writer, reader, creator = (subject("sa", Access.WRITE) for _ in range(3))
    path = f"/management/v1/permissions/{place}/assignments"
    control_plane = ("ownership", "user", "oidc~ternakdata")
    # Who created it may do everything with it, without a grant.
    lakekeeper.tuples[path] = {control_plane, ("ownership", "user", f"oidc~{creator}")}

    await client.set_access(place, {writer: Access.WRITE, reader: Access.READ})

    assert lakekeeper.tuples[path] == {
        control_plane,
        ("select", "user", f"oidc~{reader}"),
        *((name, "user", f"oidc~{writer}") for name in gets),
    }


async def test_an_object_is_found_by_name(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    lakekeeper.objects = {
        f"{CATALOG}/namespaces/ops": {"properties": {"namespace_id": "5c"}},
        f"{CATALOG}/namespaces/ops%1finner": {"properties": {"namespace_id": "6d"}},
        f"{CATALOG}/namespaces/ops/tables/orders%20eu": {"metadata": {"table-uuid": "7a"}},
        f"{CATALOG}/namespaces/ops%1finner/views/recent": {"metadata": {"view-uuid": "9e"}},
    }

    assert await client.find_object(CATALOG) == PROD
    assert await client.find_object(CATALOG, ("ops",)) == "namespace/5c"
    assert await client.find_object(CATALOG, ("ops", "inner")) == "namespace/6d"
    assert await client.find_object(CATALOG, ("ops",), "orders eu") == TABLE
    view = await client.find_object(CATALOG, ("ops", "inner"), "recent")
    assert view == f"warehouse/{CATALOG}/view/9e"
    assert await client.find_object(CATALOG, ("raw",)) is None
    assert await client.find_object(CATALOG, ("ops",), "recent") is None
    assert await client.find_object(CATALOG, ("raw",), "orders") is None


async def test_objects_are_listed_with_their_places() -> None:
    root = f"/catalog/v1/{CATALOG}/namespaces"
    ids, tables = "namespace-uuids", "table-uuids"
    # Path, parent and page → the answer. Namespace gone is dropped after it was listed.
    pages: dict[tuple[str, str | None, str | None], dict[str, object]] = {
        (root, None, None): {"namespaces": [["ops"]], ids: ["5c"], "next-page-token": "2"},
        (root, None, "2"): {"namespaces": [["gone"]], ids: ["4b"]},
        (root, "ops", None): {"namespaces": [["ops", "inner"]], ids: ["6d"]},
        (root, "ops\x1finner", None): {"namespaces": [], ids: []},
        (f"{root}/ops/tables", None, None): {
            "identifiers": [{"namespace": ["ops"], "name": "orders"}],
            tables: ["7a"],
            "next-page-token": "2",
        },
        (f"{root}/ops/tables", None, "2"): {
            "identifiers": [{"namespace": ["ops"], "name": "Items"}],
            tables: ["8b"],
        },
        (f"{root}/ops/views", None, None): {"identifiers": [], tables: []},
        (f"{root}/ops%1Finner/tables", None, None): {"identifiers": [], tables: []},
        (f"{root}/ops%1Finner/views", None, None): {
            "identifiers": [{"namespace": ["ops", "inner"], "name": "recent"}],
            tables: ["9e"],
        },
    }

    def answer(request: httpx.Request) -> httpx.Response:
        asked = request.url.params
        assert asked["returnUuids"] == "true"
        path = request.url.raw_path.decode().partition("?")[0]
        page = pages.get((path, asked.get("parent"), asked.get("pageToken")))
        return httpx.Response(200, json=page) if page else _refused(404, "does not exist")

    transport = httpx.MockTransport(answer)
    async with httpx.AsyncClient(transport=transport, base_url="http://lakekeeper") as http:
        found = await LakekeeperClient(http, STORAGE).list_objects(CATALOG)

    assert found == {
        "namespace/5c": (("ops",), None),
        "namespace/4b": (("gone",), None),
        "namespace/6d": (("ops", "inner"), None),
        TABLE: (("ops",), "orders"),
        f"warehouse/{CATALOG}/table/8b": (("ops",), "Items"),
        f"warehouse/{CATALOG}/view/9e": (("ops", "inner"), "recent"),
    }


async def test_what_is_gone_took_its_access_with_it(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    lakekeeper.gone = {TABLE, "namespace/5c", PROD}

    for place in (TABLE, "namespace/5c"):
        await client.set_access(place, {subject("sa"): Access.READ})

    # A catalog is there as long as we have it.
    with pytest.raises(CatalogServerError, match="403"):
        await client.set_access(PROD, {})
    # Lakekeeper says the same to who is no operator: then it may well be there.
    lakekeeper.gone.add("server")
    with pytest.raises(CatalogServerError, match="403"):
        await client.set_access(TABLE, {})


async def test_a_forgotten_subject_is_in_no_role_and_no_operator(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    role, (leaving, staying) = all_people(PROJECT), readers(2)
    await client.set_role_members(role, {leaving, staying})
    await client.add_operator("user:ada")

    for subject_ in (str(leaving), "user:ada", "user:never-there"):
        await client.forget_subject(subject_)

    assert lakekeeper.members == {role_of(lakekeeper, role): [f"oidc~{staying}"]}
    assert lakekeeper.tuples[SERVER] == set()
    assert lakekeeper.users.keys() == {f"oidc~{staying}"}


async def test_a_forgotten_subject_keeps_nothing(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    writer, other = subject("sa", Access.WRITE), subject("sa", Access.WRITE)
    given: dict[ProjectSubject | SubjectRole, Access] = {
        writer: Access.WRITE,
        other: Access.WRITE,
    }
    await client.set_access(PROD, given)
    table = "/management/v1/permissions/warehouse/w/table/t/assignments"
    lakekeeper.tuples[table] = {("ownership", "user", f"oidc~{writer}")}

    # Again is no error.
    for _ in range(2):
        await client.forget_subject(str(writer))

    assert lakekeeper.tuples[table] == set()
    assert {who for _, _, who in lakekeeper.tuples[ASSIGNMENTS]} == {f"oidc~{other}"}
    # It can be given access again.
    await client.set_access(PROD, given)
    assert f"oidc~{writer}" in lakekeeper.users


async def test_access_of_many_is_sent_in_parts(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    many: dict[ProjectSubject | SubjectRole, Access] = {
        subject("sa", Access.WRITE): Access.WRITE for _ in range(60)
    }

    await client.set_access(PROD, many)
    assert (len(warehouse(lakekeeper)), lakekeeper.posts) == (240, 3)

    await client.set_access(PROD, {})
    assert (len(warehouse(lakekeeper)), lakekeeper.posts) == (0, 6)


@pytest.mark.parametrize("refusal", [409, 503])
async def test_two_changes_at_the_same_time_both_succeed(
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

    async with anyio.create_task_group() as changes:
        for _ in range(2):
            changes.start_soon(client.set_access, PROD, {who: Access.READ})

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
        await LakekeeperClient(http, STORAGE).set_access(PROD, {subject("user"): Access.READ})


SERVER = "/management/v1/permissions/server/assignments"


async def test_operators_are_the_control_plane_and_who_is_asked_for(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    control_plane = ("operator", "user", "oidc~ternakdata")
    ada = ("operator", "user", "oidc~user:ada")
    lakekeeper.tuples[SERVER] = {
        control_plane,
        # Given by hand, to someone of a project, a role, and one who is no user there.
        ("operator", "user", f"oidc~{subject('user')}"),
        ("admin", "role", str(uuid.uuid7())),
        ("admin", "user", "oidc~ghost"),
    }

    fixes = await client.set_operators({"user:ada"})
    assert await client.set_operators({"user:ada"}) == []

    assert lakekeeper.tuples[SERVER] == {control_plane, ada}
    assert lakekeeper.users == {"oidc~user:ada": "human"}
    assert sorted(map(str, fixes))[0] == "gave operator to user:ada"
    assert "took admin from ghost" in map(str, fixes)
    assert len(fixes) == 4

    for _ in range(2):
        await client.add_operator("user:ben")
    assert lakekeeper.tuples[SERVER] == {control_plane, ada, ("operator", "user", "oidc~user:ben")}


async def test_a_project_has_only_our_roles_and_nobody_a_right_over_them(
    client: LakekeeperClient, lakekeeper: FakeManagementApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lakekeeper, "PAGE", 2)
    people, managers = all_people(PROJECT), owners(PROJECT)
    olivia, left, new = readers(3)
    await client.set_role_members(people, {olivia, left})
    foreign = [
        lakekeeper._create_role(
            {"provider-id": "lakekeeper", "source-id": name, "name": name}, str(PROJECT)
        ).json()["id"]
        for name in ("analysts", "other")
    ]
    project = f"/management/v1/permissions/project/{PROJECT}/assignments"
    role = f"/management/v1/permissions/role/{role_of(lakekeeper, people)}/assignments"
    control_plane = ("project_admin", "user", "oidc~ternakdata")
    lakekeeper.tuples = {
        project: {control_plane, ("project_admin", "user", f"oidc~{olivia}")},
        role: {
            ("ownership", "user", "oidc~ternakdata"),
            ("ownership", "user", f"oidc~{olivia}"),
            ("assignee", "role", foreign[1]),
        },
        ASSIGNMENTS: {("select", "role", foreign[0])},
    }
    wanted = {people: {olivia, new}, managers: {olivia}}

    fixes = await client.set_roles(PROJECT, wanted)
    assert await client.set_roles(PROJECT, wanted) == []

    assert lakekeeper.tuples[project] == {control_plane}
    assert lakekeeper.tuples[role] == {("ownership", "user", "oidc~ternakdata")}
    assert lakekeeper.tuples[ASSIGNMENTS] == set()
    assert {r["name"] for r in lakekeeper.roles.values()} == {people.name, managers.name}
    assert set(lakekeeper.members[role_of(lakekeeper, people)]) == {f"oidc~{olivia}", f"oidc~{new}"}
    assert {str(fix) for fix in fixes} == {
        f"took project_admin from {olivia}",
        "took all access from role analysts, deleted",
        "took all access from role other, deleted",
        f"gave role all-people:read to {new}",
        f"took role all-people:read from {left}",
        f"took ownership of role all-people:read from {olivia}",
        f"gave role owners:read to {olivia}",
    }


async def test_only_known_subjects_stay(
    client: LakekeeperClient, lakekeeper: FakeManagementApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lakekeeper, "PAGE", 2)
    known, *left = readers(6)
    await client.set_role_members(all_people(PROJECT), {known, *left})
    lakekeeper.users |= {"oidc~ternakdata": "application", "kubernetes~pod": "application"}

    deleted = await client.forget_others({str(known)})

    assert sorted(deleted) == sorted(["kubernetes~pod", *map(str, left)])
    assert lakekeeper.users.keys() == {f"oidc~{known}", "oidc~ternakdata"}
    assert await client.forget_others({str(known)}) == []


async def test_managed_access_is_put_back(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    await client.create_catalog(PROJECT, CATALOG, "prod", "b1")
    lakekeeper.warehouses[str(CATALOG)] = False

    assert await client.manage_access(CATALOG)
    assert not await client.manage_access(CATALOG)

    assert lakekeeper.warehouses == {str(CATALOG): True}


async def test_lakekeeper_refusing_is_an_error(lakekeeper: FakeManagementApi) -> None:
    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(403, json={"error": {"message": "forbidden"}})
        ),
    )

    with pytest.raises(CatalogServerError, match="403: forbidden"):
        await LakekeeperClient(http, STORAGE).add_operator("user:ada")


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
    lakekeeper.projects.add(str(project.id))
    catalogs = CatalogService(
        session,
        client,
        FakeObjectStorage(),
        FakeRunOutputStorage(),
        AccessApplier(session, client, login_enabled=False),
        LOCAL_PRINCIPAL,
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


# --- Roles --------------------------------------------------------------------------------


def role_of(lakekeeper: FakeManagementApi, role: SubjectRole) -> str:
    (found,) = (key for key, value in lakekeeper.roles.items() if value["source"] == role.name)
    return found


def readers(count: int) -> list[ProjectSubject]:
    return [subject("user") for _ in range(count)]


async def test_a_role_has_exactly_its_members(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    role = all_people(PROJECT)
    people = readers(250)  # more than two pages of them

    await client.set_role_members(role, set(people))

    members = lakekeeper.members[role_of(lakekeeper, role)]
    assert sorted(members) == sorted(f"oidc~{who}" for who in people)
    assert {lakekeeper.users[user] for user in members} == {"human"}

    # Only who comes and goes is changed.
    lakekeeper.member_changes.clear()
    (new,) = readers(1)
    await client.set_role_members(role, {new, *people[1:]})
    await client.set_role_members(role, {new, *people[1:]})

    assert lakekeeper.member_changes == [f"+oidc~{new}", f"-oidc~{people[0]}"]
    assert len(lakekeeper.roles) == 1


@pytest.mark.parametrize("refusal", [409, 503])
async def test_two_changes_of_a_role_at_the_same_time_both_succeed(
    lakekeeper: FakeManagementApi, refusal: int
) -> None:
    """Another request changes the members after this one read them."""
    role, refused = all_people(PROJECT), []
    leaving, joining = readers(2)
    await LakekeeperClient(
        httpx.AsyncClient(
            base_url="http://lakekeeper:8181", transport=httpx.MockTransport(lakekeeper.handle)
        ),
        STORAGE,
    ).set_role_members(role, {leaving})

    def handle(request: httpx.Request) -> httpx.Response:
        changes = "/members" in request.url.path and request.method != "GET"
        response = lakekeeper.handle(request)
        if changes and request.method not in refused:
            # It is done, by the other request.
            refused.append(request.method)
            return httpx.Response(refusal, json={"error": {"message": "refused"}})
        return response

    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(handle)
    )
    client = LakekeeperClient(http, STORAGE)

    await client.set_role_members(role, {leaving, joining})
    await client.set_role_members(role, {joining})

    assert refused == ["POST", "DELETE"]
    assert lakekeeper.members == {role_of(lakekeeper, role): [f"oidc~{joining}"]}


async def test_a_project_has_one_role_per_name(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    other = uuid.uuid7()
    lakekeeper.projects.add(str(other))
    (who,) = readers(1)

    await client.set_role_members(all_people(PROJECT), {who})
    await client.set_role_members(owners(PROJECT), set())
    await client.set_role_members(all_people(other), set())

    assert sorted((role["project"], role["name"]) for role in lakekeeper.roles.values()) == sorted(
        [
            (str(PROJECT), "all-people:read"),
            (str(PROJECT), "owners:read"),
            (str(other), "all-people:read"),
        ]
    )
    assert sorted(map(len, lakekeeper.members.values())) == [0, 0, 1]


async def test_a_role_made_meanwhile_is_used(lakekeeper: FakeManagementApi) -> None:
    """Two requests ask for it at once: Lakekeeper lets one of them make it."""
    role, first = owners(PROJECT), True

    def handle(request: httpx.Request) -> httpx.Response:
        nonlocal first
        if request.method == "GET" and first:
            first = False
            body = {"provider-id": "ternakdata", "source-id": role.name, "name": role.name}
            answer = lakekeeper.handle(request)
            lakekeeper._create_role(body, str(PROJECT))
            return answer
        return lakekeeper.handle(request)

    http = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(handle)
    )
    (who,) = readers(1)

    await LakekeeperClient(http, STORAGE).set_role_members(role, {who})

    assert lakekeeper.members == {role_of(lakekeeper, role): [f"oidc~{who}"]}


async def test_a_deleted_role_takes_its_access_with_it(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    roles = group_roles(PROJECT, uuid.uuid7())
    reads, writes = roles[Access.READ], roles[Access.WRITE]
    (who,) = readers(1)
    await client.set_role_members(reads, {who})
    await client.set_access(PROD, {reads: Access.READ, writes: Access.WRITE})
    assert {(kind, holder) for kind, holder, _ in lakekeeper.tuples[ASSIGNMENTS]} == {
        (kind, "role") for kind in ("select", "write", "create", "modify")
    }

    for _ in range(2):
        await client.delete_role(writes)

    assert lakekeeper.tuples[ASSIGNMENTS] == {("select", "role", role_of(lakekeeper, reads))}
    assert lakekeeper.members == {role_of(lakekeeper, reads): [f"oidc~{who}"]}


async def test_a_project_goes_with_its_roles_and_subjects(
    client: LakekeeperClient, lakekeeper: FakeManagementApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(lakekeeper, "PAGE", 2)
    other = uuid.uuid7()
    lakekeeper.projects.add(str(other))
    for project in (PROJECT, other):
        members = {ProjectSubject(project, uuid.uuid7(), Access.READ) for _ in range(3)}
        await client.set_role_members(all_people(project), members)
    await client.add_operator("user:ada")
    stay = {user for user in lakekeeper.users if str(PROJECT) not in user}
    assert len(stay) == 4

    for _ in range(2):
        await client.delete_project(PROJECT)

    assert lakekeeper.projects == {str(other)}
    assert [role["project"] for role in lakekeeper.roles.values()] == [str(other)]
    assert lakekeeper.users.keys() == stay


async def test_a_deleted_project_whose_subjects_stayed_loses_them_on_the_next_try(
    client: LakekeeperClient, lakekeeper: FakeManagementApi
) -> None:
    await client.set_role_members(all_people(PROJECT), set(readers(2)))

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE" and "/user/" in request.url.path:
            return _refused(503, "unavailable")
        return lakekeeper.handle(request)

    failing = httpx.AsyncClient(
        base_url="http://lakekeeper:8181", transport=httpx.MockTransport(handle)
    )
    with pytest.raises(CatalogServerError, match="503"):
        await LakekeeperClient(failing, STORAGE).delete_project(PROJECT)
    assert (lakekeeper.projects, len(lakekeeper.users)) == (set(), 2)

    await client.delete_project(PROJECT)

    assert lakekeeper.users == {}


async def test_a_role_of_a_missing_project_is_an_error(client: LakekeeperClient) -> None:
    with pytest.raises(CatalogServerError, match="403"):
        await client.set_role_members(all_people(uuid.uuid7()), set(readers(1)))
