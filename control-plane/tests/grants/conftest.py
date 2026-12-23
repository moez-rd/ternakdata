"""A project to try grants on, against the in-memory catalog server."""

import uuid
from collections.abc import AsyncGenerator, Callable
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access, ProjectSubject, subjects_of
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import CatalogObjectNotFoundError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.transformations.models import Transformation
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
GROUPS = f"{PROJECT}/groups"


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

    async def group(self, name: str, *members: str) -> str:
        """Makes a group with these receivers in it: a receiver itself, by its name. Its URL."""
        made = await self.client.post(GROUPS, json={"display_name": name})
        assert made.status_code == 201, made.text
        self.receivers[name] = {"kind": "group", "id": made.json()["id"]}
        url = f"{GROUPS}/{made.json()['id']}"
        for member in members:
            joined = await self.client.put(f"{url}/members/{await self.user_id(member)}")
            assert joined.status_code == 204, joined.text
        return url

    async def user_id(self, to: str) -> str:
        if to == "person":
            return self.receivers[to]["user_id"]
        members = (await self.client.get(f"{PROJECT}/members")).json()
        (account,) = (m for m in members if m["service_account"])
        return account["user_id"]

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


class Sales:
    """Project Sales as PostgreSQL has it: Olivia owns it, Max is a member who has not logged
    in, etl and reader its service accounts, and Ada a platform admin outside of it. All people
    read catalog prod, and not payroll, which Max and reader read and etl writes. The catalog
    server has the project and the catalogs only."""

    def __init__(self) -> None:
        self.project = Project(display_name="Sales", status=ProjectStatus.ACTIVE)
        self.olivia = User(email="olivia@example.com", issuer="idp", subject="1")
        self.max = User(email="max@example.com")
        self.ada = User(email="ada@example.com", is_platform_admin=True)
        self.nina = User(email="nina@example.com")

    async def save(self, session: AsyncSession, catalog_server: FakeCatalogServer) -> None:
        session.add_all([self.project, self.olivia, self.max, self.ada, self.nina])
        await session.flush()
        project_id = self.project.id
        self.etl = User(name="etl", project_id=project_id)
        self.reader = User(name="reader", project_id=project_id)
        self.prod, self.payroll, self.failed = (
            Catalog(
                project_id=project_id,
                sql_name=name,
                display_name=name,
                bucket=f"bucket-{name}",
                status=status,
            )
            for name, status in (
                ("prod", CatalogStatus.ACTIVE),
                ("payroll", CatalogStatus.ACTIVE),
                ("failed", CatalogStatus.FAILED),
            )
        )
        session.add_all([self.etl, self.reader, self.prod, self.payroll, self.failed])
        await session.flush()
        for user, role in (
            (self.olivia, ProjectRole.OWNER),
            (self.max, ProjectRole.MEMBER),
            (self.etl, ProjectRole.MEMBER),
            (self.reader, ProjectRole.MEMBER),
        ):
            session.add(ProjectMember(project_id=project_id, user_id=user.id, role=role))
        await session.flush()
        for catalog, user, access in (
            (self.prod, None, Access.READ),
            (self.failed, None, Access.READ),
            (self.payroll, self.max, Access.READ),
            (self.payroll, self.reader, Access.READ),
            (self.payroll, self.etl, Access.WRITE),
        ):
            session.add(
                Grant(
                    project_id=project_id,
                    all_people=user is None,
                    user_id=user.id if user else None,
                    catalog_id=catalog.id,
                    access=access,
                )
            )
        await session.commit()
        catalog_server.projects = {project_id: "sales"}
        catalog_server.catalogs = {self.prod.id: "b1", self.payroll.id: "b2"}

    def readers(self, *users: User | None) -> frozenset[ProjectSubject]:
        """The read subjects of these people. None: the local user."""
        return frozenset(
            ProjectSubject(self.project.id, user.id if user else None, Access.READ)
            for user in users
        )

    def account(self, user: User, access: Access) -> ProjectSubject:
        return ProjectSubject(self.project.id, user.id, access, is_service_account=True)


@pytest.fixture
async def sales(session: AsyncSession, catalog_server: FakeCatalogServer) -> Sales:
    sales = Sales()
    await sales.save(session, catalog_server)
    return sales


@pytest.fixture
async def open_db(test_database: str) -> AsyncGenerator[OpenDb]:
    """Sessions with a transaction each, which keep what they commit until the test ends."""
    engine = create_async_engine(test_database, poolclass=NullPool)
    open_db = async_sessionmaker(engine, expire_on_commit=False)
    try:
        yield open_db
    finally:
        async with open_db() as session:
            for model in (Transformation, Catalog, ProjectMember, User, Project):
                await session.execute(delete(model))
            await session.commit()
        await engine.dispose()
