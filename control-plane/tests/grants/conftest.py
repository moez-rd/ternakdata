"""A project to try grants on, against the in-memory catalog server."""

import uuid
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog
from control_plane.issuer.subjects import Access, ProjectSubject, subjects_of
from control_plane.ports import CatalogObjectNotFoundError
from control_plane.users.models import User
from tests.conftest import (
    AccessRefusedError,
    FakeCatalogServer,
    SignedIn,
    grant_object,
    make_table,
)

PROJECT = "/api/v1/projects/@sales"
GRANTS = f"{PROJECT}/grants"


class Lab:
    """Catalog lab of project sales, closed: tables ops.orders and ops.items, view ops.recent,
    and table raw.events. Person Max and service account etl have no grant."""

    def __init__(
        self, client: httpx.AsyncClient, session: AsyncSession, server: FakeCatalogServer
    ) -> None:
        self.client = client
        self.session = session
        self.server = server
        self.receivers: dict[str, dict[str, str]] = {"all_people": {"kind": "all_people"}}

    async def start(self) -> None:
        await self.client.post("/api/v1/projects", json={"display_name": "sales"})
        body = {"display_name": "lab", "sql_name": "lab", "all_people_read": False}
        created = await self.client.post(f"{PROJECT}/catalogs", json=body)
        self.id = uuid.UUID(created.json()["id"])
        added = await self.client.post(f"{PROJECT}/members", json={"email": "max@example.com"})
        account = await self.client.post(f"{PROJECT}/service-accounts", json={"name": "etl"})
        self.receivers["person"] = {"kind": "person", "user_id": added.json()["user_id"]}
        self.receivers["service_account"] = {
            "kind": "service_account",
            "id": account.json()["id"],
        }
        for namespace, name in (("ops", "orders"), ("ops", "items"), ("raw", "events")):
            self.server.add_table(self.id, make_table((namespace,), name))
        self.server.views[self.id, ("ops",)] = {"recent"}

    async def put(
        self, on: str | dict[str, Any], access: str = "read", to: str = "service_account"
    ) -> httpx.Response:
        on = grant_object(on) if isinstance(on, str) else on
        body = {"receiver": self.receivers[to], "object": on, "access": access}
        return await self.client.put(GRANTS, json=body)

    async def give(
        self, on: str | dict[str, Any], access: str = "read", to: str = "service_account"
    ) -> dict[str, Any]:
        given = await self.put(on, access, to)
        assert given.status_code == 200, given.text
        return given.json()

    async def take(self, grant: dict[str, Any]) -> None:
        assert (await self.client.delete(f"{GRANTS}/{grant['id']}")).status_code == 204

    async def grants(self) -> list[dict[str, Any]]:
        return (await self.client.get(GRANTS)).json()

    async def signed_in(
        self, to: str = "service_account", access: Access = Access.WRITE
    ) -> SignedIn:
        """The catalog server as the receiver finds it with its reading or writing token."""
        name = User.name == "etl" if to == "service_account" else User.email == "max@example.com"
        user = (await self.session.scalars(select(User).where(name))).one()
        project_id = (await self.session.scalars(select(Catalog.project_id))).one()
        subjects = subjects_of(project_id, user.id, is_service_account=user.email is None)
        subject: ProjectSubject = subjects[access]
        return self.server.signed_in(subject)


@pytest.fixture
async def lab(
    client: httpx.AsyncClient, session: AsyncSession, catalog_server: FakeCatalogServer
) -> Lab:
    lab = Lab(client, session, catalog_server)
    await lab.start()
    return lab


def allows(call: Callable[[], None]) -> bool:
    try:
        call()
    except CatalogObjectNotFoundError, AccessRefusedError:
        return False
    return True
