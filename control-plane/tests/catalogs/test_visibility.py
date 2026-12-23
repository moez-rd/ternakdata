"""Who sees which catalogs, namespaces and tables: through the services, and so the API, and
through MCP."""

from collections.abc import Awaitable, Callable
from typing import Any

import pytest
from mcp import Client
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.catalogs.models import Catalog
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.errors import NotFoundError
from control_plane.grants.models import Grant
from control_plane.grants.schemas import GrantGive
from control_plane.mcp_server.server import create_mcp_server
from control_plane.members.models import ProjectRole
from control_plane.members.schemas import MemberAdd
from control_plane.ports import Namespace
from control_plane.projects.schemas import ProjectCreate
from control_plane.runtime import Runtime
from control_plane.service_accounts.schemas import ServiceAccountCreate
from control_plane.users.admission import principal_of
from control_plane.users.models import User
from control_plane.users.schemas import UserCreate
from tests.conftest import FakeCatalogServer, make_table

pytestmark = pytest.mark.anyio

# Every table of the closed catalogs, hr and lab.
TABLES: dict[str, list[tuple[Namespace, str]]] = {
    "hr": [(("pay",), "salaries")],
    "lab": [
        (("ops",), "items"),
        (("ops",), "orders"),
        (("ops", "daily"), "counts"),
        (("ops", "daily"), "totals"),
        (("raw",), "events"),
    ],
}
ALL = {
    *("hr", "hr.pay", "hr.pay.salaries"),
    *("lab", "lab.ops", "lab.ops.items", "lab.ops.orders", "lab.raw", "lab.raw.events"),
    *("lab.ops.daily", "lab.ops.daily.counts", "lab.ops.daily.totals"),
}


class Viewers:
    """Project Sales with the closed catalogs hr and lab: Olivia owns it, Max is a member, etl
    its service account. Ada is a platform admin and Nina nobody, both outside of it."""

    def __init__(self, session: AsyncSession, runtime: Runtime, server: FakeCatalogServer) -> None:
        self.session = session
        self.runtime = runtime
        self.server = server
        self.who: dict[str, Principal] = {}

    async def setup(self) -> None:
        admin = LOCAL_PRINCIPAL
        project = await self.runtime.projects(self.session, admin).create(
            ProjectCreate(display_name="Sales")
        )
        self.project = project.short_id
        for name, tables in TABLES.items():
            catalog = await self.catalogs(admin).create(
                self.project, CatalogCreate(sql_name=name, display_name=name, all_people_read=False)
            )
            for namespace, table in tables:
                self.server.add_table(catalog.id, make_table(namespace, table))
        members = self.runtime.members(self.session, admin)
        await members.add(
            self.project, MemberAdd(email="olivia@example.com", role=ProjectRole.OWNER)
        )
        await members.add(self.project, MemberAdd(email="max@example.com"))
        users = self.runtime.users(self.session, admin)
        await users.create(UserCreate(email="nina@example.com"))
        await users.create(UserCreate(email="ada@example.com", is_platform_admin=True))
        account = await self.runtime.service_accounts(self.session, admin).create(
            self.project, ServiceAccountCreate(name="etl")
        )
        for user in await self.session.scalars(select(User)):
            name = user.email.partition("@")[0] if user.email else "etl"
            self.who[name] = principal_of(user, ())
        self.receivers = {
            "max": {"kind": "person", "user_id": self.who["max"].user_id},
            "etl": {"kind": "service_account", "id": account.short_id},
            "all people": {"kind": "all_people"},
        }

    def catalogs(self, principal: Principal) -> CatalogService:
        return self.runtime.catalogs(self.session, principal)

    async def give(
        self, to: str, catalog: str, *namespace: str, table: str | None = None, access: str = "read"
    ) -> Grant:
        on = {"catalog": catalog, "namespace": list(namespace) or None, "table": table}
        request = {"receiver": self.receivers[to], "object": on, "access": access}
        grants = self.runtime.grants(self.session, LOCAL_PRINCIPAL)
        return await grants.give(self.project, GrantGive.model_validate(request))

    async def seen(self, name: str) -> set[str]:
        """Everything that the lists show, each as in SQL. Checks that exactly the tables among
        it can be described."""
        catalogs = self.catalogs(self.who[name])

        async def namespaces(catalog: str, parent: Namespace) -> list[Namespace]:
            return list(await catalogs.list_namespaces(self.project, catalog, parent))

        async def tables(catalog: str, namespace: Namespace) -> list[str]:
            return list(await catalogs.list_tables(self.project, catalog, namespace))

        listed = [c.sql_name for c in await catalogs.list(self.project)]
        seen = await walk(listed, namespaces, tables)
        for catalog, held in TABLES.items():
            for namespace, table in held:
                call = catalogs.describe_table(self.project, catalog, namespace, table)
                if ".".join((catalog, *namespace, table)) in seen:
                    assert (await call).name == table
                else:
                    with pytest.raises(NotFoundError):
                        await call
        return seen

    async def seen_in_mcp(self, name: str) -> set[str]:
        server = create_mcp_server(
            self.runtime.open_mcp_services, caller=lambda ctx: self.who[name]
        )
        async with Client(server) as client:

            async def call(tool: str, **arguments: Any) -> Any:
                result = await client.call_tool(tool, {"project": self.project, **arguments})
                assert not result.is_error, result.content
                assert result.structured_content is not None
                return result.structured_content["result"]

            async def namespaces(catalog: str, parent: Namespace) -> list[Namespace]:
                found = await call("list_namespaces", catalog=catalog, parent=list(parent))
                return [tuple(namespace) for namespace in found]

            async def tables(catalog: str, namespace: Namespace) -> list[str]:
                return await call("list_tables", catalog=catalog, namespace=list(namespace))

            listed = [c["sql_name"] for c in await call("list_catalogs")]
            return await walk(listed, namespaces, tables)


async def walk(
    catalogs: list[str],
    namespaces: Callable[[str, Namespace], Awaitable[list[Namespace]]],
    tables: Callable[[str, Namespace], Awaitable[list[str]]],
) -> set[str]:
    seen = set(catalogs)
    for catalog in catalogs:
        waiting = await namespaces(catalog, ())
        while waiting:
            namespace = waiting.pop()
            path = ".".join((catalog, *namespace))
            seen |= {path, *(f"{path}.{table}" for table in await tables(catalog, namespace))}
            waiting += await namespaces(catalog, namespace)
    return seen


@pytest.fixture
async def viewers(
    session: AsyncSession, runtime: Runtime, catalog_server: FakeCatalogServer
) -> Viewers:
    viewers = Viewers(session, runtime, catalog_server)
    await viewers.setup()
    return viewers


async def test_owners_and_platform_admins_see_everything(viewers: Viewers) -> None:
    for name in ("olivia", "ada"):
        assert await viewers.seen(name) == ALL
        assert await viewers.seen_in_mcp(name) == ALL


async def test_without_a_grant_nothing_is_seen(viewers: Viewers) -> None:
    for name in ("max", "etl"):
        assert await viewers.seen(name) == set()
        assert await viewers.seen_in_mcp(name) == set()


async def test_the_project_does_not_exist_for_an_outsider(viewers: Viewers) -> None:
    await viewers.give("all people", "lab")

    with pytest.raises(NotFoundError, match=f"^Project '{viewers.project}' not found$"):
        await viewers.catalogs(viewers.who["nina"]).list(viewers.project)
    with pytest.raises(NotFoundError, match=f"^Project '{viewers.project}' not found$"):
        await viewers.catalogs(viewers.who["nina"]).list_namespaces(viewers.project, "lab")


@pytest.mark.parametrize("name", ["max", "etl"])
@pytest.mark.parametrize(
    ("on", "table", "seen"),
    [
        (("lab",), None, {name for name in ALL if name.startswith("lab")}),
        (("lab", "raw"), None, {"lab", "lab.raw", "lab.raw.events"}),
        # What a namespace holds includes the namespaces in it.
        (("lab", "ops"), None, {name for name in ALL if name.startswith("lab.ops")} | {"lab"}),
        # A parent shows for what is in it, and only that.
        (
            ("lab", "ops", "daily"),
            None,
            {"lab", "lab.ops", "lab.ops.daily", "lab.ops.daily.counts", "lab.ops.daily.totals"},
        ),
        (("lab", "ops"), "orders", {"lab", "lab.ops", "lab.ops.orders"}),
        (
            ("lab", "ops", "daily"),
            "counts",
            {"lab", "lab.ops", "lab.ops.daily", "lab.ops.daily.counts"},
        ),
    ],
)
async def test_a_grant_shows_its_object_and_what_that_is_in(
    viewers: Viewers, name: str, on: tuple[str, ...], table: str | None, seen: set[str]
) -> None:
    await viewers.give(name, *on, table=table)

    assert await viewers.seen(name) == seen
    assert await viewers.seen_in_mcp(name) == seen


async def test_grants_add_up(viewers: Viewers) -> None:
    await viewers.give("max", "lab", "ops", table="items")
    await viewers.give("all people", "lab", "raw")
    await viewers.give("max", "hr", access="write")

    assert await viewers.seen("max") == {
        *("hr", "hr.pay", "hr.pay.salaries"),
        *("lab", "lab.ops", "lab.ops.items", "lab.raw", "lab.raw.events"),
    }


async def test_a_service_account_is_not_in_all_people(viewers: Viewers) -> None:
    await viewers.give("all people", "lab")

    assert "lab.raw.events" in await viewers.seen("max")
    assert await viewers.seen("etl") == set()


async def test_what_is_taken_away_is_hidden_again(viewers: Viewers) -> None:
    grant = await viewers.give("max", "lab")
    await viewers.runtime.grants(viewers.session, LOCAL_PRINCIPAL).take(
        viewers.project, grant.short_id
    )

    assert await viewers.seen("max") == set()


async def test_a_grant_on_a_name_that_nothing_has_shows_nothing(viewers: Viewers) -> None:
    await viewers.give("max", "hr", "pay", table="bonuses")
    await viewers.give("max", "lab", "later")

    assert await viewers.seen("max") == set()


async def test_names_are_compared_without_case(viewers: Viewers) -> None:
    lab = await viewers.session.scalar(select(Catalog.id).where(Catalog.sql_name == "lab"))
    assert lab is not None
    viewers.server.add_table(lab, make_table(("Mixed",), "Orders"))
    viewers.server.add_table(lab, make_table(("Mixed",), "Items"))
    await viewers.give("max", "lab", "mixed", table="ORDERS")

    assert await viewers.seen("max") == {"lab", "lab.Mixed", "lab.Mixed.Orders"}


async def test_a_dot_in_a_name_opens_no_other_namespace(viewers: Viewers) -> None:
    lab = await viewers.session.scalar(select(Catalog.id).where(Catalog.sql_name == "lab"))
    assert lab is not None
    viewers.server.add_table(lab, make_table(("ops.daily",), "secrets"))
    await viewers.give("max", "lab", "ops", "daily")

    namespaces = await viewers.catalogs(viewers.who["max"]).list_namespaces(viewers.project, "lab")
    assert namespaces == [("ops",)]


async def test_a_failed_catalog_shows_to_those_who_may_read_it(viewers: Viewers) -> None:
    viewers.server.fail = True
    for name, open_ in (("soon", True), ("closed", False)):
        await viewers.catalogs(LOCAL_PRINCIPAL).create(
            viewers.project, CatalogCreate(sql_name=name, display_name=name, all_people_read=open_)
        )

    listed = await viewers.catalogs(viewers.who["max"]).list(viewers.project)
    assert [catalog.sql_name for catalog in listed] == ["soon"]


async def test_hidden_and_missing_names_get_the_same_answer(viewers: Viewers) -> None:
    await viewers.give("max", "lab", "ops", table="orders")
    catalogs = viewers.catalogs(viewers.who["max"])
    project = viewers.project

    async def message(call: Awaitable[object]) -> str:
        with pytest.raises(NotFoundError) as error:
            await call
        return str(error.value)

    # hr and raw are hidden; nothing is named no.
    for ask in (
        lambda name: catalogs.get(project, name),
        lambda name: catalogs.list_namespaces(project, name),
        lambda name: catalogs.list_tables(project, name, ("pay",)),
        lambda name: catalogs.describe_table(project, name, ("pay",), "salaries"),
        lambda name: viewers.runtime.volumes(viewers.session, viewers.who["max"]).list(
            project, name
        ),
    ):
        answer = await message(ask("hr"))
        assert answer == f"Catalog 'hr' not found in project '{project}'"
        assert answer.replace("'hr'", "'no'") == await message(ask("no"))
    for ask in (
        lambda name: catalogs.list_namespaces(project, "lab", (name,)),
        lambda name: catalogs.list_tables(project, "lab", (name,)),
    ):
        assert await message(ask("raw")) == "Namespace 'lab.raw' not found"
        assert await message(ask("no")) == "Namespace 'lab.no' not found"
    for name in ("items", "no"):
        assert (
            await message(catalogs.describe_table(project, "lab", ("ops",), name))
            == f"Table 'lab.ops.{name}' not found"
        )
    # And so do the names that an owner finds missing.
    owner = viewers.catalogs(viewers.who["olivia"])
    assert (
        await message(owner.list_tables(project, "lab", ("no",))) == "Namespace 'lab.no' not found"
    )
