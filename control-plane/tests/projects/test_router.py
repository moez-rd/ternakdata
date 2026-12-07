import httpx
import pytest

from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio

PROJECTS = "/api/v1/projects"


async def create(client: httpx.AsyncClient, slug: str = "sales") -> httpx.Response:
    return await client.post(PROJECTS, json={"slug": slug, "display_name": "Sales"})


async def test_create_and_get(client: httpx.AsyncClient) -> None:
    created = await create(client)

    assert created.status_code == 201
    body = created.json()
    assert body["slug"] == "sales"
    assert body["status"] == "active"
    assert "catalog_server_project_id" not in body
    assert (await client.get(f"{PROJECTS}/sales")).json() == body


async def test_list(client: httpx.AsyncClient) -> None:
    await create(client, "alpha")
    await create(client, "beta")

    response = await client.get(PROJECTS)

    assert [p["slug"] for p in response.json()] == ["alpha", "beta"]


@pytest.mark.parametrize("slug", ["ab", "Sales", "sales_team", "-sales", "sales-", "new"])
async def test_invalid_slug_is_rejected(client: httpx.AsyncClient, slug: str) -> None:
    assert (await create(client, slug)).status_code == 422


async def test_unknown_field_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        PROJECTS, json={"slug": "sales", "display_name": "Sales", "owner": "me"}
    )

    assert response.status_code == 422


async def test_duplicate_slug_returns_409(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await create(client)

    assert response.status_code == 409
    assert response.json() == {"detail": "Slug 'sales' is already taken"}


async def test_unknown_project_returns_404(client: httpx.AsyncClient) -> None:
    assert (await client.get(f"{PROJECTS}/missing")).status_code == 404


async def test_rename(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.patch(f"{PROJECTS}/sales", json={"display_name": "  Sales Team "})

    assert response.json()["display_name"] == "Sales Team"


async def test_failed_project_can_be_retried(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    assert (await create(client)).json()["status"] == "failed"
    catalog_server.fail = False

    response = await client.post(f"{PROJECTS}/sales/retry")

    assert response.json()["status"] == "active"


async def test_delete(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.delete(f"{PROJECTS}/sales")).status_code == 422  # no confirm_slug
    wrong = await client.delete(f"{PROJECTS}/sales", params={"confirm_slug": "x"})
    assert wrong.status_code == 400
    deleted = await client.delete(f"{PROJECTS}/sales", params={"confirm_slug": "sales"})
    assert deleted.status_code == 204
    assert (await client.get(f"{PROJECTS}/sales")).status_code == 404


async def test_delete_with_catalog_server_down_returns_502(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await create(client)
    catalog_server.fail = True

    response = await client.delete(f"{PROJECTS}/sales", params={"confirm_slug": "sales"})

    assert response.status_code == 502
    assert response.json() == {"detail": "Catalog server is unreachable"}
