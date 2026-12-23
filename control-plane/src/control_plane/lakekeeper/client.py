from collections.abc import AsyncGenerator, Set
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.lakekeeper.iceberg import table_from_metadata
from control_plane.ports import (
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    Namespace,
    NamespaceNotEmptyError,
    Table,
)

PROJECT_PATH = "/management/v1/project"
WAREHOUSE_PATH = "/management/v1/warehouse"
SERVER_ASSIGNMENTS_PATH = "/management/v1/permissions/server/assignments"
WAREHOUSE_ASSIGNMENTS_PATH = "/management/v1/permissions/warehouse/{}/assignments"
MANAGED_ACCESS_PATH = "/management/v1/permissions/warehouse/{}/managed-access"
USER_PATH = "/management/v1/user"
# Lakekeeper's user id for a subject of its OpenID provider, the issuer.
USER_PREFIX = "oidc~"
# Unrestricted access to everything: what the control plane and platform admins get.
OPERATOR = "operator"
# Warehouse assignments by access, inherited by the catalog's namespaces and tables.
# `select` reads; `write` changes what tables hold; `create` makes namespaces and tables;
# `modify` drops and renames them, as dbt does to replace a model. `modify` implies
# `write` and `select`: they are listed to be read at a glance.
GRANTS = {
    Access.READ: ("select",),
    Access.WRITE: ("select", "write", "create", "modify"),
}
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


# What Lakekeeper answers when an assignment to write is there already, and when another
# request writes it at the same moment: OpenFGA then aborts one of the two.
ASSIGNMENT_CONFLICTS = (httpx.codes.CONFLICT, httpx.codes.SERVICE_UNAVAILABLE)


class _AssignmentsChanged(CatalogServerError):
    """Another request may have written the same assignments."""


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
        # create_project uses our project id as the Lakekeeper project id.
        response = await self._send(
            "DELETE", PROJECT_PATH, headers={"x-project-id": str(project_id)}
        )
        if response.status_code not in (httpx.codes.NO_CONTENT, httpx.codes.NOT_FOUND):
            raise _error(response)

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        await self._create_warehouse(project_id, catalog_id, name, bucket)
        # Not part of creating a warehouse, so also for one a failed attempt left behind.
        # Lakekeeper accepts it again when it is on already.
        response = await self._send(
            "POST", MANAGED_ACCESS_PATH.format(catalog_id), json={"managed-access": True}
        )
        if not response.is_success:
            raise _error(response)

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
            headers={"x-project-id": str(project_id)},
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

    async def grant_subject(self, catalog_id: UUID, subject: ProjectSubject) -> None:
        # Makes the assignments of its access the only ones it has on the catalog.
        await self._register_user(
            str(subject), "application" if subject.is_service_account else "human"
        )
        path = WAREHOUSE_ASSIGNMENTS_PATH.format(catalog_id)
        user = _user(str(subject))
        wanted = {(kind, user) for kind in GRANTS[subject.access]}
        for last_try in (False, True):
            # Compared with what is there first: Lakekeeper refuses to write an assignment
            # twice, and a grant is asked for again after every start.
            current = {(kind, who) for kind, who in await self._assignments(path) if who == user}
            try:
                await self._update_assignments(
                    path,
                    writes=wanted - current,
                    # From an older version of GRANTS.
                    deletes=current - wanted,
                )
                return
            except _AssignmentsChanged:
                # Another first use wrote them since: look again. If OpenFGA is really
                # unavailable, that fails as well.
                if last_try:
                    raise

    async def operators(self) -> set[str]:
        current = await self._assignments(SERVER_ASSIGNMENTS_PATH)
        return {
            user.removeprefix(USER_PREFIX)
            for kind, user in current
            if kind == OPERATOR and user.startswith(USER_PREFIX)
        }

    async def set_operator(self, subject: str, operator: bool) -> None:
        current = await self._assignments(SERVER_ASSIGNMENTS_PATH)
        assignment = (OPERATOR, _user(subject))
        if operator and assignment not in current:
            await self._register_user(subject, "human")
            await self._update_assignments(SERVER_ASSIGNMENTS_PATH, writes={assignment})
        elif not operator and assignment in current:
            await self._update_assignments(SERVER_ASSIGNMENTS_PATH, deletes={assignment})

    async def _register_user(self, subject: str, user_type: str) -> None:
        """Registers `subject` as a Lakekeeper user before its first request. Lakekeeper
        would otherwise create it on that request, and several first requests at once (a
        run opening the catalog in parallel) race to create it: all but one fail with 500.
        Users stay after their grants go, so Lakekeeper's audit log keeps naming them."""
        response = await self._send(
            "POST",
            USER_PATH,
            json={
                "id": _user(subject),
                "name": subject,
                "user-type": user_type,
                "update-if-exists": True,
            },
        )
        if not response.is_success:
            raise _error(response)

    async def _assignments(self, path: str) -> set[tuple[str, str]]:
        """The (type, user) pairs assigned at `path`. Assignments to roles are left out."""
        response = await self._send("GET", path)
        if response.status_code != httpx.codes.OK:
            raise _error(response)
        return {
            (item["type"], item["user"])
            for item in response.json()["assignments"]
            if "user" in item
        }

    async def _update_assignments(
        self,
        path: str,
        writes: Set[tuple[str, str]] = frozenset(),
        deletes: Set[tuple[str, str]] = frozenset(),
    ) -> None:
        if not writes and not deletes:
            return
        response = await self._send(
            "POST",
            path,
            json={
                "writes": [{"type": kind, "user": user} for kind, user in sorted(writes)],
                "deletes": [{"type": kind, "user": user} for kind, user in sorted(deletes)],
            },
        )
        if response.status_code in ASSIGNMENT_CONFLICTS:
            raise _AssignmentsChanged(str(_error(response)))
        if not response.is_success:
            raise _error(response)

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

    async def _pages(self, path: str, params: dict[str, str], key: str) -> AsyncGenerator[Any]:
        """Every item under `key` in a paged Iceberg REST list response."""
        token: str | None = None
        while True:
            response = await self._send(
                "GET", path, params={**params, "pageToken": token} if token else params
            )
            _raise_for_catalog_status(response)
            body = response.json()
            for item in body.get(key) or []:
                yield item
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
            raise CatalogServerError(f"Lakekeeper is unreachable ({type(exc).__name__})") from exc


def _user(subject: str) -> str:
    return USER_PREFIX + subject


def _namespace_path(namespace: Namespace) -> str:
    # The Iceberg REST spec joins nested namespace levels with the unit separator (0x1F).
    return quote(NAMESPACE_SEPARATOR.join(namespace), safe="")


def _raise_for_catalog_status(response: httpx.Response) -> None:
    if response.status_code == httpx.codes.NOT_FOUND:
        raise CatalogObjectNotFoundError(_message(response))
    if response.status_code != httpx.codes.OK:
        raise _error(response)


def _error(response: httpx.Response) -> CatalogServerError:
    return CatalogServerError(f"Lakekeeper returned {response.status_code}: {_message(response)}")


def _message(response: httpx.Response) -> str:
    # Management and Iceberg REST errors share this shape: {"error": {"message": ...}}.
    try:
        return response.json()["error"]["message"]
    except ValueError, KeyError, TypeError:
        return response.text[:200]
