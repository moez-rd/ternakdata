from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote
from uuid import UUID

import httpx

from control_plane.lakekeeper.iceberg import table_from_metadata
from control_plane.ports import (
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    Namespace,
    Table,
)

PROJECT_PATH = "/management/v1/project"
WAREHOUSE_PATH = "/management/v1/warehouse"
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
