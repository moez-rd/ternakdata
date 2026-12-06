from uuid import UUID

import httpx
import pytest

from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

CATALOGS = "/api/v1/projects/sales/catalogs"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})


async def create(client: httpx.AsyncClient, slug: str = "prod") -> httpx.Response:
    return await client.post(CATALOGS, json={"slug": slug, "display_name": "Production"})


async def test_create_and_get(client: httpx.AsyncClient) -> None:
    created = await create(client)

    assert created.status_code == 201
    body = created.json()
    assert (body["slug"], body["status"]) == ("prod", "active")
    assert body["bucket"] == f"ternakdata-{body['id']}"
    assert (await client.get(f"{CATALOGS}/prod")).json() == body


async def test_list(client: httpx.AsyncClient) -> None:
    await create(client, "prod")
    await create(client, "sandbox")

    response = await client.get(CATALOGS)

    assert [c["slug"] for c in response.json()] == ["prod", "sandbox"]


@pytest.mark.parametrize("slug", ["p", "Prod", "prod-eu", "1prod", "spark_catalog"])
async def test_invalid_slug_is_rejected(client: httpx.AsyncClient, slug: str) -> None:
    assert (await create(client, slug)).status_code == 422


async def test_unknown_field_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        CATALOGS, json={"slug": "prod", "display_name": "Production", "role": "production"}
    )

    assert response.status_code == 422


async def test_unknown_project_returns_404(client: httpx.AsyncClient) -> None:
    assert (await client.get("/api/v1/projects/missing/catalogs")).status_code == 404


async def test_delete_with_tables_returns_409(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.non_empty.add(UUID((await create(client)).json()["id"]))

    response = await client.delete(f"{CATALOGS}/prod", params={"confirm_slug": "prod"})

    assert response.status_code == 409
    assert (await client.get(f"{CATALOGS}/prod")).status_code == 200


async def test_delete(client: httpx.AsyncClient) -> None:
    await create(client)

    deleted = await client.delete(f"{CATALOGS}/prod", params={"confirm_slug": "prod"})

    assert deleted.status_code == 204
    assert (await client.get(f"{CATALOGS}/prod")).status_code == 404


async def test_project_with_catalogs_returns_409_on_delete(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.delete("/api/v1/projects/sales", params={"confirm_slug": "sales"})

    assert response.status_code == 409
    assert response.json() == {"detail": "Project 'sales' still has catalogs. Delete them first."}
