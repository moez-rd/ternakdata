"""The members and users endpoints. Who may call them is tested in test_access."""

import httpx
import pytest

pytestmark = pytest.mark.anyio

MEMBERS = "/api/v1/projects/sales/members"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})


async def test_add_change_and_remove_a_member(client: httpx.AsyncClient) -> None:
    added = await client.post(MEMBERS, json={"email": "pat@example.com", "role": "owner"})
    assert added.status_code == 201
    member = added.json()
    assert (member["email"], member["role"], member["pending"]) == (
        "pat@example.com",
        "owner",
        True,
    )

    other = (await client.post(MEMBERS, json={"email": "sam@example.com"})).json()
    changed = await client.patch(f"{MEMBERS}/{other['user_id']}", json={"role": "owner"})
    assert changed.json()["role"] == "owner"

    assert (await client.delete(f"{MEMBERS}/{member['user_id']}")).status_code == 204
    assert [m["email"] for m in (await client.get(MEMBERS)).json()] == ["sam@example.com"]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"email": "pat@example.com", "name": "agent"},
        # Service accounts are not registered by an IdP subject: they use tdk_ tokens.
        {"subject": "service-account-agent"},
        {"email": "not-an-email"},
        {"email": "pat@example.com", "role": "admin"},
    ],
)
async def test_invalid_member_is_rejected(client: httpx.AsyncClient, body: dict) -> None:
    assert (await client.post(MEMBERS, json=body)).status_code == 422


async def test_register_and_remove_a_user(client: httpx.AsyncClient) -> None:
    created = await client.post(
        "/api/v1/users", json={"email": "Ada@Example.com", "is_platform_admin": True}
    )
    assert created.status_code == 201
    user = created.json()
    assert (user["email"], user["is_platform_admin"]) == ("ada@example.com", True)
    assert (
        await client.post("/api/v1/users", json={"email": "ada@example.com"})
    ).status_code == 409

    updated = await client.patch(f"/api/v1/users/{user['id']}", json={"is_platform_admin": False})
    assert updated.json()["is_platform_admin"] is False
    assert (await client.delete(f"/api/v1/users/{user['id']}")).status_code == 204
    assert (await client.get("/api/v1/users")).json() == []
