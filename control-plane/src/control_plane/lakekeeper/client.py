import itertools
from collections.abc import AsyncGenerator, Mapping, Set
from dataclasses import dataclass
from typing import Any, Literal, NamedTuple
from urllib.parse import quote
from uuid import UUID

import httpx

from control_plane.issuer.subjects import (
    ADMIN_PREFIX,
    CONTROL_PLANE,
    Access,
    ProjectSubject,
    SubjectRole,
    parse_subject,
    subject_prefix,
)
from control_plane.lakekeeper.iceberg import stored_table, table_from_metadata
from control_plane.ports import (
    AccessFix,
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    CatalogServerUnreachableError,
    Namespace,
    NamespaceNotEmptyError,
    StoredObject,
    Table,
)

PROJECT_PATH = "/management/v1/project"
WAREHOUSE_PATH = "/management/v1/warehouse"
SERVER_ASSIGNMENTS_PATH = "/management/v1/permissions/server/assignments"
# Of a catalog, namespace, table or view: by its place (find_object).
ASSIGNMENTS_PATH = "/management/v1/permissions/{}/assignments"
WAREHOUSE_ACCESS_PATH = "/management/v1/permissions/warehouse/{}"
MANAGED_ACCESS_PATH = f"{WAREHOUSE_ACCESS_PATH}/managed-access"
USER_PATH = "/management/v1/user"
ROLE_PATH = "/management/v1/role"
# Lakekeeper's user id for a subject of its OpenID provider, the issuer.
USER_PREFIX = "oidc~"
# Marks the roles we make: Lakekeeper finds a role by this and its name with us.
ROLE_PROVIDER = "ternakdata"
# Unrestricted access to everything: what the control plane and platform admins get.
OPERATOR = "operator"
# Assignments by access, inherited by all that an object holds.
# `select` reads; `write` changes what tables hold; `create` makes namespaces and tables;
# `modify` drops and renames them, as dbt does to replace a model. `modify` implies
# `write` and `select`: they are listed to be read at a glance.
GRANTS = {
    Access.READ: ("select",),
    Access.WRITE: ("select", "write", "create", "modify"),
}
# A table or view holds nothing to create.
NOT_ON_TABLES = "create"
# OpenFGA takes at most this many assignments in one request.
MAX_ASSIGNMENTS = 100
# Iceberg REST catalog API. Lakekeeper's prefix for a warehouse is its id.
CATALOG_PATH = "/catalog/v1"
NAMESPACE_SEPARATOR = "\x1f"


@dataclass(frozen=True)
class S3Storage:
    """The object storage as Lakekeeper and query engines reach it."""

    endpoint: str
    region: str
    access_key: str
    secret_key: str


# What Lakekeeper answers when an assignment to write is there already, when one to delete is
# not, and when another request changes it at the same moment: OpenFGA then aborts one of the
# two.
ASSIGNMENT_CONFLICTS = (
    httpx.codes.CONFLICT,
    httpx.codes.NOT_FOUND,
    httpx.codes.SERVICE_UNAVAILABLE,
)


class _AssignmentsChanged(CatalogServerError):
    """Another request may have written the same assignments."""


class _Forbidden(CatalogServerError):
    """Lakekeeper's 403, which it also answers for an object that is not there."""


class _Assignment(NamedTuple):
    """What one user or role is given, on the server or on one object."""

    type: str
    holder: str  # "user" or "role"
    id: str


class LakekeeperClient:
    """CatalogServer backed by Lakekeeper: its management API for projects and catalogs,
    its Iceberg REST catalog API for namespaces and tables.

    Our catalogs are Lakekeeper warehouses, with our catalog id as the warehouse id.
    """

    def __init__(self, http: httpx.AsyncClient, storage: S3Storage) -> None:
        self._http = http
        self._storage = storage

    async def create_project(self, project_id: UUID, name: str) -> str:
        response = await self._send(
            "POST",
            PROJECT_PATH,
            json={"project-id": str(project_id), "project-name": name},
        )
        if response.status_code == httpx.codes.CONFLICT:
            return str(project_id)
        if response.status_code != httpx.codes.CREATED:
            raise _error(response)
        return response.json()["project-id"]

    async def delete_project(self, project_id: UUID) -> None:
        response = await self._send("DELETE", PROJECT_PATH, headers=_in_project(project_id))
        if response.status_code == httpx.codes.CONFLICT:
            # Lakekeeper keeps a project that still has roles.
            roles = self._pages(ROLE_PATH, {}, "roles", _in_project(project_id))
            for role_id in [role["id"] async for role in roles]:
                await self._delete_role(project_id, role_id)
            response = await self._send("DELETE", PROJECT_PATH, headers=_in_project(project_id))
        if response.status_code not in (httpx.codes.NO_CONTENT, httpx.codes.NOT_FOUND):
            raise _error(response)
        # Users belong to no project in Lakekeeper: they would stay.
        prefix = _user(subject_prefix(project_id))
        users = [user["id"] async for user in self._pages(USER_PATH, {}, "users")]
        for user_id in users:
            if user_id.startswith(prefix):
                await self._delete_user(user_id)

    async def _delete_role(self, project_id: UUID, role_id: str) -> None:
        response = await self._send(
            "DELETE", f"{ROLE_PATH}/{role_id}", headers=_in_project(project_id)
        )
        if response.status_code not in (httpx.codes.NO_CONTENT, httpx.codes.NOT_FOUND):
            raise _error(response)

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        await self._create_warehouse(project_id, catalog_id, name, bucket)
        # Not part of creating a warehouse, so also for one a failed attempt left behind.
        await self.manage_access(catalog_id)

    async def manage_access(self, catalog_id: UUID) -> bool:
        response = await self._send("GET", WAREHOUSE_ACCESS_PATH.format(catalog_id))
        if response.status_code != httpx.codes.OK:
            raise _error(response)
        if response.json()["managed-access"]:
            return False
        response = await self._send(
            "POST", MANAGED_ACCESS_PATH.format(catalog_id), json={"managed-access": True}
        )
        if not response.is_success:
            raise _error(response)
        return True

    async def _create_warehouse(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        # Lakekeeper answers a repeated create with 400 (storage profile overlap), not
        # 409, so look first: a retry after a timeout finds the warehouse already there.
        existing = await self._send("GET", f"{WAREHOUSE_PATH}/{catalog_id}")
        if existing.status_code == httpx.codes.OK:
            return
        if existing.status_code != httpx.codes.NOT_FOUND:
            raise _error(existing)

        response = await self._send(
            "POST",
            WAREHOUSE_PATH,
            headers=_in_project(project_id),
            json={
                "warehouse-id": str(catalog_id),
                "warehouse-name": name,
                "storage-profile": {
                    "type": "s3",
                    "flavor": "s3-compat",
                    "bucket": bucket,
                    "endpoint": self._storage.endpoint,
                    "region": self._storage.region,
                    "path-style-access": True,
                    # No STS yet: engines get access through remote signing.
                    "sts-enabled": False,
                },
                "storage-credential": {
                    "type": "s3",
                    "credential-type": "access-key",
                    "access-key-id": self._storage.access_key,
                    "secret-access-key": self._storage.secret_key,
                },
            },
        )
        if response.status_code != httpx.codes.CREATED:
            raise _error(response)

    async def delete_catalog(self, catalog_id: UUID) -> None:
        response = await self._send("DELETE", f"{WAREHOUSE_PATH}/{catalog_id}")
        if response.status_code == httpx.codes.CONFLICT:
            raise CatalogNotEmptyError(
                "The catalog still holds namespaces or tables. Drop them first."
            )
        if response.status_code not in (httpx.codes.NO_CONTENT, httpx.codes.NOT_FOUND):
            raise _error(response)

    async def set_role_members(
        self, role: SubjectRole, members: Set[ProjectSubject]
    ) -> list[AccessFix]:
        role_id = await self._role_id(role)
        for last_try in (False, True):
            try:
                return await self._set_role_members(role, role_id, members)
            except _AssignmentsChanged:
                # As for access: look again, once.
                if last_try:
                    raise
        raise AssertionError("unreachable")

    async def _set_role_members(
        self, role: SubjectRole, role_id: str, members: Set[ProjectSubject]
    ) -> list[AccessFix]:
        path = f"{ROLE_PATH}/{role_id}/members"
        in_project = _in_project(role.project_id)
        current = {
            member["id"]
            async for member in self._pages(path, {"type": "user"}, "members", in_project)
        }
        wanted = {_user(str(subject)) for subject in members}
        joining, leaving = sorted(wanted - current), sorted(current - wanted)
        if joining:
            for user in joining:
                await self._register(user.removeprefix(USER_PREFIX))
            response = await self._send(
                "POST",
                path,
                headers=in_project,
                json={"members": [{"type": "user", "id": user} for user in joining]},
            )
            _raise_for_change(response)
        for user in leaving:
            response = await self._send(
                "DELETE", f"{path}/user/{quote(user, safe='')}", headers=in_project
            )
            _raise_for_change(response)
        return [
            AccessFix(given, f"role {role}", user.removeprefix(USER_PREFIX))
            for given, users in ((True, joining), (False, leaving))
            for user in users
        ]

    async def delete_role(self, role: SubjectRole) -> None:
        if (role_id := await self._find_role(role)) is not None:
            await self._delete_role(role.project_id, role_id)

    async def set_roles(
        self, project_id: UUID, members: Mapping[SubjectRole, Set[ProjectSubject]]
    ) -> list[AccessFix]:
        fixes = await self._make_assignments(ASSIGNMENTS_PATH.format(f"project/{project_id}"), {})
        ours = {(ROLE_PROVIDER, role.name) for role in members}
        roles = self._pages(ROLE_PATH, {}, "roles", _in_project(project_id))
        for role in [role async for role in roles]:
            if (role["provider-id"], role["source-id"]) not in ours:
                await self._delete_role(project_id, role["id"])
                fixes.append(AccessFix(False, "all access", f"role {role['name']}, deleted"))
        for role, subjects in members.items():
            fixes += await self.set_role_members(role, subjects)
            # Roles can be members too, and whoever owns a role decides who is in it.
            rights = await self._make_assignments(
                ASSIGNMENTS_PATH.format(f"role/{await self._role_id(role)}"),
                {_Assignment("assignee", "user", _user(str(who))): who for who in subjects},
            )
            fixes += [fix._replace(right=f"{fix.right} of role {role}") for fix in rights]
        return fixes

    async def find_object(
        self, catalog_id: UUID, namespace: Namespace = (), table: str | None = None
    ) -> str | None:
        # A place is the object's part of its path in the permissions API.
        catalog = f"warehouse/{catalog_id}"
        if not namespace:
            return catalog
        if table is None:
            path = f"{CATALOG_PATH}/{catalog_id}/namespaces/{_namespace_path(namespace)}"
            found = await self._find(path)
            return f"namespace/{found['properties']['namespace_id']}" if found else None
        if (loaded := await self._load(catalog_id, namespace, table)) is None:
            return None
        kind, found = loaded
        return f"{catalog}/{kind}/{found['metadata'][f'{kind}-uuid']}"

    async def _load(
        self, catalog_id: UUID, namespace: Namespace, name: str
    ) -> tuple[Literal["table", "view"], dict[str, Any]] | None:
        """The table or view of that name, as the Iceberg REST API gives it."""
        path = f"{CATALOG_PATH}/{catalog_id}/namespaces/{_namespace_path(namespace)}"
        # A view and a table cannot share a name.
        if found := await self._find(f"{path}/tables/{quote(name, safe='')}"):
            return "table", found
        if found := await self._find(f"{path}/views/{quote(name, safe='')}"):
            return "view", found
        return None

    async def list_objects(self, catalog_id: UUID) -> dict[str, tuple[Namespace, str | None]]:
        found: dict[str, tuple[Namespace, str | None]] = {}
        parents: list[Namespace] = [()]
        while parents:
            parent = parents.pop()
            for namespace_id, levels in await self._list_ids(catalog_id, parent, "namespaces"):
                namespace = tuple(levels)
                found[f"namespace/{namespace_id}"] = (namespace, None)
                parents.append(namespace)
            if not parent:
                continue
            for kind in ("table", "view"):
                for object_id, identifier in await self._list_ids(catalog_id, parent, f"{kind}s"):
                    place = f"warehouse/{catalog_id}/{kind}/{object_id}"
                    found[place] = (parent, identifier["name"])
        return found

    async def _list_ids(
        self, catalog_id: UUID, namespace: Namespace, kind: str
    ) -> list[tuple[str, Any]]:
        """The ids and names of the namespaces, tables or views directly in `namespace`. None
        if it was dropped meanwhile."""
        path = f"{CATALOG_PATH}/{catalog_id}/namespaces"
        params = {"returnUuids": "true"}
        names, ids = "identifiers", "table-uuids"
        if kind == "namespaces":
            names, ids = "namespaces", "namespace-uuids"
            if namespace:
                params["parent"] = NAMESPACE_SEPARATOR.join(namespace)
        else:
            path = f"{path}/{_namespace_path(namespace)}/{kind}"
        try:
            return [
                (object_id, name)
                async for body in self._bodies(path, params)
                for object_id, name in zip(body[ids] or [], body[names], strict=True)
            ]
        except CatalogObjectNotFoundError:
            if not namespace:
                raise
            return []

    async def _find(self, path: str) -> dict[str, Any] | None:
        response = await self._send("GET", path)
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        if response.status_code != httpx.codes.OK:
            raise _error(response)
        return response.json()

    async def set_access(
        self, place: str, access: Mapping[ProjectSubject | SubjectRole, Access]
    ) -> list[AccessFix]:
        on_table = not _is_catalog(place) and place.startswith("warehouse/")
        try:
            holders = {
                (
                    ("role", await self._role_id(holder))
                    if isinstance(holder, SubjectRole)
                    else ("user", _user(str(holder)))
                ): holder
                for holder in access
            }
            wanted = {
                _Assignment(name, *key): holder
                for key, holder in holders.items()
                for name in GRANTS[access[holder]]
                if not (on_table and name == NOT_ON_TABLES)
            }
            return await self._make_assignments(ASSIGNMENTS_PATH.format(place), wanted)
        except _Forbidden:
            if _is_catalog(place):
                raise
            # An operator is refused only what is not there. So if the control plane still is
            # one, which this checks, the object is gone.
            await self._assignments(SERVER_ASSIGNMENTS_PATH)
            return []

    async def _make_assignments(
        self, path: str, wanted: Mapping[_Assignment, ProjectSubject | SubjectRole | str]
    ) -> list[AccessFix]:
        """Makes `wanted`, each with whom it is for, all that is assigned at `path`, but for
        what the control plane has. Platform admins lose nothing by it: they are operators."""
        for last_try in (False, True):
            # Compared with what is there first: Lakekeeper refuses to write an assignment
            # twice, or to delete one that is not there.
            current = {
                assignment
                for assignment in await self._assignments(path)
                if (assignment.holder, assignment.id) != ("user", _user(CONTROL_PLANE))
            }
            writes, deletes = wanted.keys() - current, current - wanted.keys()
            for subject in sorted({str(wanted[a]) for a in writes if a.holder == "user"}):
                await self._register(subject)
            try:
                await self._update_assignments(path, writes=writes, deletes=deletes)
            except _AssignmentsChanged:
                # Another request changed them since: look again. If OpenFGA is really
                # unavailable, that fails as well.
                if last_try:
                    raise
                continue
            # A role by its name, if it is one of ours.
            names = {(a.holder, a.id): str(holder) for a, holder in wanted.items()}
            return [
                AccessFix(
                    given, a.type, names.get((a.holder, a.id), a.id.removeprefix(USER_PREFIX))
                )
                for given, changed in ((False, deletes), (True, writes))
                for a in sorted(changed)
            ]
        raise AssertionError("unreachable")

    async def _role_id(self, role: SubjectRole) -> str:
        """Lakekeeper's id for `role`, made now if it is not there."""
        if found := await self._find_role(role):
            return found
        response = await self._send(
            "POST",
            ROLE_PATH,
            headers=_in_project(role.project_id),
            json={"name": role.name, "provider-id": ROLE_PROVIDER, "source-id": role.name},
        )
        if response.status_code == httpx.codes.CREATED:
            return response.json()["id"]
        # A conflict: another request made it meanwhile.
        if response.status_code == httpx.codes.CONFLICT and (found := await self._find_role(role)):
            return found
        raise _error(response)

    async def _find_role(self, role: SubjectRole) -> str | None:
        response = await self._send(
            "GET",
            ROLE_PATH,
            headers=_in_project(role.project_id),
            params={"providerIds": ROLE_PROVIDER, "sourceIds": role.name},
        )
        if response.status_code != httpx.codes.OK:
            raise _error(response)
        roles = response.json()["roles"]
        return roles[0]["id"] if roles else None

    async def forget_subject(self, subject: str) -> None:
        # Lakekeeper lists nobody's ownership, but deleting a user takes it all.
        await self._delete_user(_user(subject))

    async def _delete_user(self, user_id: str) -> None:
        response = await self._send("DELETE", f"{USER_PATH}/{quote(user_id, safe='')}")
        if not response.is_success and response.status_code != httpx.codes.NOT_FOUND:
            raise _error(response)

    async def forget_others(self, subjects: Set[str]) -> list[str]:
        keep = {_user(subject) for subject in (*subjects, CONTROL_PLANE)}
        # All of them first: deleting while listing would skip some.
        users = [user["id"] async for user in self._pages(USER_PATH, {}, "users")]
        others = [user_id for user_id in users if user_id not in keep]
        for user_id in others:
            await self._delete_user(user_id)
        return [user_id.removeprefix(USER_PREFIX) for user_id in others]

    async def set_operators(self, subjects: Set[str]) -> list[AccessFix]:
        wanted = {_Assignment(OPERATOR, "user", _user(subject)): subject for subject in subjects}
        return await self._make_assignments(SERVER_ASSIGNMENTS_PATH, wanted)

    async def add_operator(self, subject: str) -> None:
        assignment = _Assignment(OPERATOR, "user", _user(subject))
        if assignment not in await self._assignments(SERVER_ASSIGNMENTS_PATH):
            await self._register(subject)
            await self._update_assignments(SERVER_ASSIGNMENTS_PATH, writes={assignment})

    async def _register(self, subject: str) -> None:
        """Registers `subject` as a Lakekeeper user before its first request. Lakekeeper
        would otherwise create it on that request, and several first requests at once (a
        run opening the catalog in parallel) race to create it: all but one fail with 500.
        Users stay after their grants go, until they are forgotten."""
        is_account = not subject.startswith(ADMIN_PREFIX) and (
            parse_subject(subject).is_service_account
        )
        response = await self._send(
            "POST",
            USER_PATH,
            json={
                "id": _user(subject),
                "name": subject,
                "user-type": "application" if is_account else "human",
                "update-if-exists": True,
            },
        )
        if not response.is_success:
            raise _error(response)

    async def _assignments(self, path: str) -> set[_Assignment]:
        response = await self._send("GET", path)
        if response.status_code != httpx.codes.OK:
            raise _error(response)
        return {
            _Assignment(item["type"], holder, item[holder])
            for item in response.json()["assignments"]
            for holder in ("user", "role")
            if holder in item
        }

    async def _update_assignments(
        self,
        path: str,
        writes: Set[_Assignment] = frozenset(),
        deletes: Set[_Assignment] = frozenset(),
    ) -> None:
        # What is taken away goes first: if a later request fails, nobody has too much.
        changes = [("deletes", a) for a in sorted(deletes)] + [
            ("writes", a) for a in sorted(writes)
        ]
        for batch in itertools.batched(changes, MAX_ASSIGNMENTS, strict=False):
            update: dict[str, list[dict[str, str]]] = {"writes": [], "deletes": []}
            for change, a in batch:
                update[change].append({"type": a.type, a.holder: a.id})
            response = await self._send("POST", path, json=update)
            _raise_for_change(response)

    async def create_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        response = await self._send(
            "POST",
            f"{CATALOG_PATH}/{catalog_id}/namespaces",
            json={"namespace": list(namespace)},
        )
        if response.status_code == httpx.codes.CONFLICT:
            return
        _raise_for_catalog_status(response)

    async def drop_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        path = f"{CATALOG_PATH}/{catalog_id}/namespaces/{_namespace_path(namespace)}"
        response = await self._send("DELETE", path)
        if response.status_code == httpx.codes.CONFLICT:
            raise NamespaceNotEmptyError(
                f"Namespace {'.'.join(namespace)} still holds tables or namespaces. "
                "Drop them first."
            )
        if response.status_code not in (httpx.codes.NO_CONTENT, httpx.codes.NOT_FOUND):
            raise _error(response)

    async def list_namespaces(self, catalog_id: UUID, parent: Namespace = ()) -> list[Namespace]:
        params = {"parent": NAMESPACE_SEPARATOR.join(parent)} if parent else {}
        pages = self._pages(f"{CATALOG_PATH}/{catalog_id}/namespaces", params, "namespaces")
        return [tuple(namespace) async for namespace in pages]

    async def list_tables(self, catalog_id: UUID, namespace: Namespace) -> list[str]:
        path = f"{CATALOG_PATH}/{catalog_id}/namespaces/{_namespace_path(namespace)}/tables"
        return [identifier["name"] async for identifier in self._pages(path, {}, "identifiers")]

    async def load_table(self, catalog_id: UUID, namespace: Namespace, name: str) -> Table:
        path = (
            f"{CATALOG_PATH}/{catalog_id}/namespaces/{_namespace_path(namespace)}"
            f"/tables/{quote(name, safe='')}"
        )
        response = await self._send("GET", path)
        _raise_for_catalog_status(response)
        return table_from_metadata(namespace, name, response.json()["metadata"])

    async def find_stored(
        self, catalog_id: UUID, namespace: Namespace, name: str
    ) -> StoredObject | None:
        if (loaded := await self._load(catalog_id, namespace, name)) is None:
            return None
        kind, found = loaded
        return (
            stored_table(found)
            if kind == "table"
            else StoredObject(kind, found["metadata-location"])
        )

    async def _pages(
        self, path: str, params: dict[str, str], key: str, headers: dict[str, str] | None = None
    ) -> AsyncGenerator[Any]:
        """Every item under `key` in a paged list response, of either API."""
        async for body in self._bodies(path, params, headers):
            for item in body.get(key) or []:
                yield item

    async def _bodies(
        self, path: str, params: dict[str, str], headers: dict[str, str] | None = None
    ) -> AsyncGenerator[dict[str, Any]]:
        token: str | None = None
        while True:
            response = await self._send(
                "GET",
                path,
                headers=headers,
                params={**params, "pageToken": token} if token else params,
            )
            _raise_for_catalog_status(response)
            body = response.json()
            yield body
            token = body.get("next-page-token")
            if not token:
                return

    async def _send(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        json: Any = None,
    ) -> httpx.Response:
        try:
            return await self._http.request(method, path, headers=headers, params=params, json=json)
        except httpx.HTTPError as exc:
            raise CatalogServerUnreachableError(
                f"Lakekeeper is unreachable ({type(exc).__name__})"
            ) from exc


def _in_project(project_id: UUID) -> dict[str, str]:
    """Names the project of a management request. Its id there is ours (create_project)."""
    return {"x-project-id": str(project_id)}


def _user(subject: str) -> str:
    return USER_PREFIX + subject


def _is_catalog(place: str) -> bool:
    return place.startswith("warehouse/") and place.count("/") == 1


def _namespace_path(namespace: Namespace) -> str:
    # The Iceberg REST spec joins nested namespace levels with the unit separator (0x1F).
    return quote(NAMESPACE_SEPARATOR.join(namespace), safe="")


def _raise_for_catalog_status(response: httpx.Response) -> None:
    if response.status_code == httpx.codes.NOT_FOUND:
        raise CatalogObjectNotFoundError(_message(response))
    if response.status_code != httpx.codes.OK:
        raise _error(response)


def _raise_for_change(response: httpx.Response) -> None:
    """For a change of assignments or of a role's members."""
    if response.status_code in ASSIGNMENT_CONFLICTS:
        raise _AssignmentsChanged(str(_error(response)))
    if not response.is_success:
        raise _error(response)


def _error(response: httpx.Response) -> CatalogServerError:
    kind = _Forbidden if response.status_code == httpx.codes.FORBIDDEN else CatalogServerError
    return kind(f"Lakekeeper returned {response.status_code}: {_message(response)}")


def _message(response: httpx.Response) -> str:
    # Management and Iceberg REST errors share this shape: {"error": {"message": ...}}.
    try:
        return response.json()["error"]["message"]
    except ValueError, KeyError, TypeError:
        return response.text[:200]
