import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.connections.models import Connection
from control_plane.deps import get_secret_box
from control_plane.sealing import SecretBox
from tests.conftest import FakePostgresProbe

pytestmark = pytest.mark.anyio

CONNECTIONS = "/api/v1/projects/sales/connections"
SHOP = {
    "slug": "shop",
    "display_name": "Shop",
    "kind": "postgres",
    "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
    "secret": "s3cret",
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})


async def test_create(client: httpx.AsyncClient) -> None:
    response = await client.post(CONNECTIONS, json=SHOP)

    assert response.status_code == 201
    body = response.json()
    assert (body["slug"], body["kind"]) == ("shop", "postgres")
    # Defaults filled in; the secret is never returned.
    assert body["settings"] == {
        "host": "db.internal",
        "port": 5432,
        "database": "shop",
        "user": "reader",
        "sslmode": "prefer",
    }
    assert body["address"] == "db.internal:5432/shop"
    assert "secret" not in body and "s3cret" not in response.text


async def test_secret_is_stored_sealed(
    client: httpx.AsyncClient, session: AsyncSession, secret_box: SecretBox
) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    connection = await session.scalar(select(Connection).where(Connection.slug == "shop"))

    assert connection is not None
    assert b"s3cret" not in connection.sealed_secrets
    assert "s3cret" not in str(connection.settings)
    assert secret_box.open(connection.sealed_secrets, connection.id.bytes) == {"secret": "s3cret"}


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await client.post(CONNECTIONS, json=SHOP)
    await client.post(CONNECTIONS, json={**SHOP, "slug": "crm", "display_name": "CRM"})

    listed = (await client.get(CONNECTIONS)).json()
    got = await client.get(f"{CONNECTIONS}/shop")

    assert [c["slug"] for c in listed] == ["crm", "shop"]
    assert got.json()["display_name"] == "Shop"
    assert (await client.get(f"{CONNECTIONS}/nope")).status_code == 404


async def test_duplicate_slug_is_a_conflict(client: httpx.AsyncClient) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    assert (await client.post(CONNECTIONS, json=SHOP)).status_code == 409


@pytest.mark.parametrize(
    "change",
    [
        {"slug": "Shop"},
        {"slug": "new"},
        {"kind": "oracle"},
        {"secret": None},
        {"settings": {"host": "", "database": "shop", "user": "reader"}},
        {"settings": {"host": "db", "database": "shop", "user": "reader", "port": 0}},
        {"settings": {"host": "db", "database": "shop", "user": "reader", "sslmode": "on"}},
        {"settings": {"host": "db", "database": "shop", "user": "reader", "password": "x"}},
    ],
)
async def test_invalid_body_is_rejected(client: httpx.AsyncClient, change: dict) -> None:
    assert (await client.post(CONNECTIONS, json={**SHOP, **change})).status_code == 422


async def test_update_keeps_what_is_not_given(
    client: httpx.AsyncClient, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    response = await client.patch(f"{CONNECTIONS}/shop", json={"display_name": "Shop DB"})
    await client.post(f"{CONNECTIONS}/shop/test")

    assert response.status_code == 200
    assert response.json()["display_name"] == "Shop DB"
    assert response.json()["settings"]["host"] == "db.internal"
    assert postgres_probe.logins[-1].secret == "s3cret"


async def test_update_replaces_settings_and_secret(
    client: httpx.AsyncClient, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)
    settings = {"host": "db2", "port": 6432, "database": "shop", "user": "reader2"}

    await client.patch(f"{CONNECTIONS}/shop", json={"settings": settings, "secret": "new"})
    await client.post(f"{CONNECTIONS}/shop/test")

    login = postgres_probe.logins[-1]
    assert (login.settings.host, login.settings.port, login.settings.user, login.secret) == (
        "db2",
        6432,
        "reader2",
        "new",
    )


async def test_another_host_needs_a_new_password(
    client: httpx.AsyncClient, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)
    settings = {"host": "db.internal", "database": "shop", "user": "reader"}

    refused = await client.patch(
        f"{CONNECTIONS}/shop", json={"settings": settings | {"host": "evil.example.com"}}
    )
    other_database = await client.patch(
        f"{CONNECTIONS}/shop", json={"settings": settings | {"database": "sales"}}
    )
    await client.post(f"{CONNECTIONS}/shop/test")

    assert refused.status_code == 400
    assert other_database.status_code == 200
    login = postgres_probe.logins[-1]
    assert (login.settings.host, login.settings.database, login.secret) == (
        "db.internal",
        "sales",
        "s3cret",
    )


async def test_delete(client: httpx.AsyncClient) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    assert (await client.delete(f"{CONNECTIONS}/shop")).status_code == 204
    assert (await client.get(f"{CONNECTIONS}/shop")).status_code == 404


async def test_test_connects_with_the_saved_login(
    client: httpx.AsyncClient, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    response = await client.post(f"{CONNECTIONS}/shop/test")

    assert response.status_code == 204
    (login,) = postgres_probe.logins
    assert (
        login.settings.host,
        login.settings.port,
        login.settings.database,
        login.settings.user,
        login.secret,
    ) == (
        "db.internal",
        5432,
        "shop",
        "reader",
        "s3cret",
    )
    assert "s3cret" not in repr(login)


async def test_failed_test_says_why(
    client: httpx.AsyncClient, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)
    postgres_probe.error = "db.internal:5432 refused the user name or password"

    response = await client.post(f"{CONNECTIONS}/shop/test")

    assert response.status_code == 502
    assert response.json() == {"detail": "db.internal:5432 refused the user name or password"}


async def test_list_objects(client: httpx.AsyncClient) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    response = await client.get(f"{CONNECTIONS}/shop/objects")

    assert response.status_code == 200
    assert response.json() == [
        {
            "name": "orders",
            "columns": [
                {"name": "id", "type": "bigint", "nullable": False},
                {"name": "total", "type": "numeric(12,2)", "nullable": True},
            ],
            "primary_key": ["id"],
        }
    ]
    assert (await client.get(f"{CONNECTIONS}/shop/objects?scope=sales")).json() == []


async def test_the_scope_is_checked_as_the_source_takes_it(client: httpx.AsyncClient) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    response = await client.get(f"{CONNECTIONS}/shop/objects", params={"scope": "x; drop"})

    assert response.status_code == 400
    assert "Not a scope of PostgreSQL" in response.text


async def test_deleting_the_project_deletes_its_connections(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await client.post(CONNECTIONS, json=SHOP)

    response = await client.delete("/api/v1/projects/sales", params={"confirm_slug": "sales"})

    assert response.status_code == 204
    assert await session.scalar(select(Connection)) is None


async def test_undecryptable_secret_returns_conflict_until_replaced(
    client: httpx.AsyncClient, app: FastAPI, postgres_probe: FakePostgresProbe
) -> None:
    await client.post(CONNECTIONS, json=SHOP)
    other_key = SecretBox("another-test-key-that-is-long-enough")
    app.dependency_overrides[get_secret_box] = lambda: other_key

    tested = await client.post(f"{CONNECTIONS}/shop/test")
    listed = await client.get(f"{CONNECTIONS}/shop/objects")

    expected = {"detail": "The secret of connection 'shop' cannot be decrypted: enter it again"}
    assert (tested.status_code, tested.json()) == (409, expected)
    assert (listed.status_code, listed.json()) == (409, expected)

    replaced = await client.patch(f"{CONNECTIONS}/shop", json={"secret": "fresh"})
    retested = await client.post(f"{CONNECTIONS}/shop/test")

    assert replaced.status_code == 200
    assert retested.status_code == 204
    assert postgres_probe.logins[-1].secret == "fresh"
