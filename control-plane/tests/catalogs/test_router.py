from uuid import UUID

import httpx
import pytest

from tests.conftest import FakeCatalogServer, make_table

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


async def test_description_is_optional_and_editable(client: httpx.AsyncClient) -> None:
    created = (await create(client)).json()
    assert created["description"] == ""

    updated = await client.patch(f"{CATALOGS}/prod", json={"description": "Orders and refunds"})

    assert updated.json()["description"] == "Orders and refunds"
    assert updated.json()["display_name"] == "Production"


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


async def explore(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Catalog prod, holding bronze.orders and an empty silver.daily."""
    catalog_id = UUID((await create(client)).json()["id"])
    catalog_server.add_table(catalog_id, make_table(("bronze",), "orders"))
    catalog_server.add_namespace(catalog_id, ("silver", "daily"))


async def test_list_namespaces(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await explore(client, catalog_server)

    top = await client.get(f"{CATALOGS}/prod/namespaces")
    nested = await client.get(f"{CATALOGS}/prod/namespaces", params={"parent": ["silver"]})

    assert top.json() == [["bronze"], ["silver"]]
    assert nested.json() == [["silver", "daily"]]


async def test_list_tables(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    await explore(client, catalog_server)

    bronze = await client.get(f"{CATALOGS}/prod/tables", params={"namespace": ["bronze"]})
    daily = await client.get(f"{CATALOGS}/prod/tables", params={"namespace": ["silver", "daily"]})

    assert bronze.json() == ["orders"]
    assert daily.json() == []


async def test_describe_table(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    await explore(client, catalog_server)

    response = await client.get(f"{CATALOGS}/prod/tables/orders", params={"namespace": ["bronze"]})

    body = response.json()
    assert body["sql_name"] == "prod.bronze.orders"
    assert [column["name"] for column in body["columns"]] == ["id", "amount", "created_at"]
    assert body["current_snapshot"]["total_records"] == 1200
    # As a string: JavaScript cannot hold every 64-bit id as a number.
    assert body["current_snapshot"]["id"] == "42"


async def test_tables_need_a_namespace(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await explore(client, catalog_server)

    assert (await client.get(f"{CATALOGS}/prod/tables")).status_code == 422


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("namespaces", {"parent": ["gold"]}),
        ("tables", {"namespace": ["gold"]}),
        ("tables/nope", {"namespace": ["bronze"]}),
    ],
)
async def test_missing_namespace_or_table_returns_404(
    client: httpx.AsyncClient,
    catalog_server: FakeCatalogServer,
    path: str,
    params: dict[str, list[str]],
) -> None:
    await explore(client, catalog_server)

    response = await client.get(f"{CATALOGS}/prod/{path}", params=params)

    assert response.status_code == 404


async def test_exploring_an_inactive_catalog_returns_409(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    catalog_server.fail = True
    await create(client)  # Provisioning fails: the catalog stays "failed".
    catalog_server.fail = False

    response = await client.get(f"{CATALOGS}/prod/namespaces")

    assert response.status_code == 409


async def test_create_namespaces(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await explore(client, catalog_server)

    top = await client.post(f"{CATALOGS}/prod/namespaces", json={"namespace": ["gold"]})
    nested = await client.post(f"{CATALOGS}/prod/namespaces", json={"namespace": ["gold", "daily"]})

    assert (top.status_code, top.json()) == (201, ["gold"])
    assert nested.status_code == 201
    listed = await client.get(f"{CATALOGS}/prod/namespaces", params={"parent": ["gold"]})
    assert listed.json() == [["gold", "daily"]]


@pytest.mark.parametrize(
    ("namespace", "code"),
    [
        (["bronze"], 409),  # exists
        (["gold", "daily"], 404),  # its parent does not
        (["2024"], 422),
        (["sales-eu"], 422),
        ([], 422),
    ],
)
async def test_create_namespace_refused(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, namespace: list[str], code: int
) -> None:
    await explore(client, catalog_server)

    response = await client.post(f"{CATALOGS}/prod/namespaces", json={"namespace": namespace})

    assert response.status_code == code


async def test_delete_an_empty_namespace(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await explore(client, catalog_server)

    deleted = await client.delete(
        f"{CATALOGS}/prod/namespaces", params={"namespace": ["silver", "daily"]}
    )

    assert deleted.status_code == 204
    listed = await client.get(f"{CATALOGS}/prod/namespaces", params={"parent": ["silver"]})
    assert listed.json() == []


@pytest.mark.parametrize("namespace", [["bronze"], ["silver"]])  # a table; a namespace
async def test_delete_a_namespace_with_contents_returns_409(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer, namespace: list[str]
) -> None:
    await explore(client, catalog_server)

    response = await client.delete(f"{CATALOGS}/prod/namespaces", params={"namespace": namespace})

    assert response.status_code == 409


async def test_delete_a_namespace_with_volumes_returns_409(
    client: httpx.AsyncClient, catalog_server: FakeCatalogServer
) -> None:
    await explore(client, catalog_server)
    await client.post(f"{CATALOGS}/prod/volumes", json={"namespace": "landing", "name": "files"})

    response = await client.delete(f"{CATALOGS}/prod/namespaces", params={"namespace": ["landing"]})

    assert response.status_code == 409
    assert "volumes" in response.json()["detail"]
