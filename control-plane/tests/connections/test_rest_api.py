"""REST API connections: settings, the sealed secret, Test and Try."""

from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.connections.models import Connection
from control_plane.deps import get_secret_box
from control_plane.sealing import SecretBox
from ternakdata_connectors.rest_api.models import BasicAuth
from tests.conftest import FakeRestApiProbe

pytestmark = pytest.mark.anyio

CONNECTIONS = "/api/v1/projects/sales/connections"
SETTINGS: dict[str, Any] = {
    "base_url": "https://api.example.com/v1",
    "auth": {"type": "bearer"},
    "headers": {"Accept": "application/json"},
    "check_path": "me",
}
SHOP_API = {
    "slug": "shop-api",
    "display_name": "Shop API",
    "kind": "rest_api",
    "settings": SETTINGS,
    "secret": "t0ken",
}
ORDERS = {"name": "orders", "path": "orders", "mode": "replace"}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})


async def create(client: httpx.AsyncClient, **change: Any) -> httpx.Response:
    return await client.post(CONNECTIONS, json=SHOP_API | change)


async def stored(session: AsyncSession) -> Connection:
    connection = await session.scalar(select(Connection).where(Connection.slug == "shop-api"))
    assert connection is not None
    await session.refresh(connection)
    return connection


async def test_create(
    client: httpx.AsyncClient, session: AsyncSession, secret_box: SecretBox
) -> None:
    response = await create(client)

    assert response.status_code == 201, response.text
    assert response.json()["kind"] == "rest_api"
    assert response.json()["settings"] == SETTINGS
    assert "t0ken" not in response.text
    connection = await stored(session)
    assert b"t0ken" not in connection.sealed_secrets
    assert secret_box.open(connection.sealed_secrets, connection.id.bytes) == {"secret": "t0ken"}


@pytest.mark.parametrize(
    "change",
    [
        {"secret": None},
        {"settings": {"base_url": "https://api.example.com"}},
        {"password": "x"},
    ],
)
async def test_the_secret_goes_with_the_auth(client: httpx.AsyncClient, change: dict) -> None:
    assert (await create(client, **change)).status_code in (400, 422)


@pytest.mark.parametrize(
    "settings",
    [
        {"base_url": "ftp://api.example.com"},
        {"base_url": "https://api.example.com", "check_path": "https://other.example.com/me"},
        {"base_url": "https://api.example.com", "headers": {"Bad Header": "x"}},
        {"base_url": "https://api.example.com", "auth": {"type": "api_key", "location": "body"}},
        {"base_url": "https://api.example.com", "auth": {"type": "digest"}},
    ],
)
async def test_invalid_settings_are_rejected(client: httpx.AsyncClient, settings: dict) -> None:
    assert (await create(client, settings=settings, secret=None)).status_code == 422


async def test_without_auth_there_is_no_secret(
    client: httpx.AsyncClient, rest_api_probe: FakeRestApiProbe
) -> None:
    settings = {"base_url": "https://api.example.com"}

    response = await create(client, settings=settings, secret=None)
    await client.post(f"{CONNECTIONS}/shop-api/test")

    assert response.status_code == 201
    assert response.json()["settings"]["auth"] == {"type": "none"}
    assert rest_api_probe.logins[-1].secret is None


async def test_update_keeps_the_secret_for_the_same_auth(
    client: httpx.AsyncClient, rest_api_probe: FakeRestApiProbe
) -> None:
    await create(client)
    settings = SETTINGS | {"base_url": "https://api.example.com/v2"}

    response = await client.patch(f"{CONNECTIONS}/shop-api", json={"settings": settings})
    await client.post(f"{CONNECTIONS}/shop-api/test")

    assert response.status_code == 200
    login = rest_api_probe.logins[-1]
    assert (login.settings.base_url, login.secret) == ("https://api.example.com/v2", "t0ken")


async def test_a_new_server_needs_a_new_secret(
    client: httpx.AsyncClient, rest_api_probe: FakeRestApiProbe
) -> None:
    await create(client)
    elsewhere = SETTINGS | {"base_url": "https://evil.example.com/v1"}

    refused = await client.patch(f"{CONNECTIONS}/shop-api", json={"settings": elsewhere})
    await client.post(f"{CONNECTIONS}/shop-api/test")

    assert refused.status_code == 400
    assert rest_api_probe.logins[-1].settings.base_url == "https://api.example.com/v1"


async def test_changing_the_auth_needs_its_secret(
    client: httpx.AsyncClient, rest_api_probe: FakeRestApiProbe
) -> None:
    await create(client)
    basic = SETTINGS | {"auth": {"type": "basic", "username": "me"}}

    refused = await client.patch(f"{CONNECTIONS}/shop-api", json={"settings": basic})
    done = await client.patch(f"{CONNECTIONS}/shop-api", json={"settings": basic, "secret": "pa55"})
    await client.post(f"{CONNECTIONS}/shop-api/test")

    assert refused.status_code == 400
    assert done.status_code == 200
    assert (rest_api_probe.logins[-1].settings.auth, rest_api_probe.logins[-1].secret) == (
        BasicAuth(username="me"),
        "pa55",
    )


async def test_settings_stay_of_the_connections_kind(client: httpx.AsyncClient) -> None:
    await create(client)
    postgres = {"host": "db", "database": "shop", "user": "reader"}

    response = await client.patch(f"{CONNECTIONS}/shop-api", json={"settings": postgres})

    assert response.status_code == 400


async def test_test_calls_the_api(
    client: httpx.AsyncClient, rest_api_probe: FakeRestApiProbe
) -> None:
    await create(client)

    ok = await client.post(f"{CONNECTIONS}/shop-api/test")
    rest_api_probe.error = "GET https://api.example.com/v1/me answered 401: bad token"
    failed = await client.post(f"{CONNECTIONS}/shop-api/test")

    assert ok.status_code == 204
    login = rest_api_probe.logins[0]
    assert (login.settings.base_url, login.settings.check_path, login.secret) == (
        "https://api.example.com/v1",
        "me",
        "t0ken",
    )
    assert "t0ken" not in repr(login)
    assert (failed.status_code, failed.json()["detail"]) == (502, rest_api_probe.error)


async def test_a_rest_api_lists_no_objects(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.get(f"{CONNECTIONS}/shop-api/objects")

    assert response.status_code == 400
    assert "lacks the list_objects capability" in response.text


async def test_sample(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.post(f"{CONNECTIONS}/shop-api/sample", json={"item": ORDERS})

    assert response.status_code == 200
    assert response.json() == {
        "url": "https://api.example.com/v1/orders",
        "data_selector": None,
        "rows": [{"id": 1, "total": 9.5}],
        "row_count": 1,
    }


async def test_a_child_is_tried_with_its_parent(client: httpx.AsyncClient) -> None:
    await create(client)
    items = {"name": "items", "path": "orders/{orders.id}/items", "mode": "append"}

    alone = await client.post(f"{CONNECTIONS}/shop-api/sample", json={"item": items})
    with_parent = await client.post(
        f"{CONNECTIONS}/shop-api/sample", json={"item": items, "parent": ORDERS}
    )

    assert alone.status_code == 400
    assert "send it as the parent" in alone.text
    assert with_parent.status_code == 200


async def test_postgres_connections_have_no_sample(client: httpx.AsyncClient) -> None:
    await client.post(
        CONNECTIONS,
        json={
            "slug": "pg-db",
            "display_name": "DB",
            "kind": "postgres",
            "settings": {"host": "db", "database": "shop", "user": "reader"},
            "secret": "x",
        },
    )

    response = await client.post(f"{CONNECTIONS}/pg-db/sample", json={"item": ORDERS})

    assert response.status_code == 400


async def test_undecryptable_secret_returns_conflict_until_replaced(
    client: httpx.AsyncClient, app: FastAPI, rest_api_probe: FakeRestApiProbe
) -> None:
    await create(client)
    other_key = SecretBox("another-test-key-that-is-long-enough")
    app.dependency_overrides[get_secret_box] = lambda: other_key

    tested = await client.post(f"{CONNECTIONS}/shop-api/test")
    sampled = await client.post(f"{CONNECTIONS}/shop-api/sample", json={"item": ORDERS})
    renamed = await client.patch(f"{CONNECTIONS}/shop-api", json={"display_name": "Renamed"})

    expected = {"detail": "The secret of connection 'shop-api' cannot be decrypted: enter it again"}
    assert (tested.status_code, tested.json()) == (409, expected)
    assert (sampled.status_code, sampled.json()) == (409, expected)
    assert (renamed.status_code, renamed.json()) == (409, expected)

    replaced = await client.patch(
        f"{CONNECTIONS}/shop-api", json={"display_name": "Renamed", "secret": "fresh-t0ken"}
    )
    retested = await client.post(f"{CONNECTIONS}/shop-api/test")

    assert replaced.status_code == 200
    assert retested.status_code == 204
    assert rest_api_probe.logins[-1].secret == "fresh-t0ken"
