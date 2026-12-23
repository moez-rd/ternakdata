"""Access after a run: what it created gives its service account nothing beyond its grants, and
grants work on what has their names now."""

import uuid
from contextlib import nullcontext
from functools import partial

import anyio
import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.after_runs import check_ended_runs
from control_plane.grants.models import CheckedObject, Grant
from control_plane.issuer.subjects import Access
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import Namespace
from control_plane.projects.models import Project, ProjectStatus
from control_plane.runs.models import Run, RunStatus
from control_plane.transformations.models import Transformation
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer, FakeOrchestrator, give, make_table
from tests.grants.conftest import PROJECT, Lab, allows

pytestmark = pytest.mark.anyio

OPS = ("ops",)
MARTS = ("marts",)
TRANSFORMATIONS = f"{PROJECT}/transformations"


class Runs:
    """Runs of transformation nightly, as service account etl, which may write catalog lab."""

    def __init__(self, lab: Lab, orchestrator: FakeOrchestrator, session: AsyncSession) -> None:
        self.lab = lab
        self.orchestrator = orchestrator
        self.session = session

    async def add(self, name: str = "nightly", account: str = "etl") -> None:
        body = {
            "display_name": name,
            "kind": "dbt",
            "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
            "catalog": "lab",
            "namespace": "ops",
            "run_as_id": f"@{account}",
        }
        created = await self.lab.client.post(TRANSFORMATIONS, json=body)
        assert created.status_code == 201, created.text

    async def start(self, name: str = "nightly") -> str:
        queued = await self.lab.client.post(f"{TRANSFORMATIONS}/@{name}/runs", json={})
        assert queued.status_code == 202, queued.text
        await self.orchestrator.claimed_spec(queued.json()["id"])
        return queued.json()["id"]

    async def check(self) -> bool:
        open_db: OpenDb = lambda: nullcontext(self.session)  # noqa: E731
        return await check_ended_runs(open_db, self.lab.server, login_enabled=False)

    async def end(self, run_id: str, status: RunStatus = RunStatus.SUCCEEDED) -> None:
        await self.orchestrator.finish(run_id, status)
        assert await self.check()


@pytest.fixture
async def runs(lab: Lab, orchestrator: FakeOrchestrator, session: AsyncSession) -> Runs:
    await lab.give("lab", "write")
    runs = Runs(lab, orchestrator, session)
    await runs.add()
    return runs


def recreate(lab: Lab, who: str, name: str = "orders") -> None:
    """Drops the table and creates it again, as `who`."""
    run = lab.server.signed_in(who)
    run.drop(lab.id, OPS, name)
    run.create_table(lab.id, make_table(OPS, name))


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED])
async def test_a_run_owns_nothing_after_it_ended(lab: Lab, runs: Runs, status: RunStatus) -> None:
    run_id = await runs.start()
    etl = await lab.signed_in()
    etl.create_namespace(lab.id, MARTS)
    etl.create_table(lab.id, make_table(MARTS))
    etl.create_view(lab.id, MARTS, "latest")
    await runs.check()
    assert len(lab.server.owners) == 3  # it still runs

    await runs.end(run_id, status)

    assert lab.server.owners == {}
    # Its grant is enough to go on.
    etl.write(lab.id, MARTS, "orders")
    lab.server.rename(lab.id, MARTS, "orders", "old_orders")
    etl.create_table(lab.id, make_table(MARTS))
    etl.drop(lab.id, MARTS, "old_orders")
    etl.drop(lab.id, MARTS, "latest")


@pytest.mark.parametrize("change", ["lower", "take"])
async def test_without_write_an_account_loses_what_its_runs_created(
    lab: Lab, runs: Runs, change: str
) -> None:
    run_id = await runs.start()
    etl = await lab.signed_in()
    etl.create_namespace(lab.id, MARTS)
    etl.create_table(lab.id, make_table(MARTS))
    await runs.end(run_id)

    if change == "lower":
        await lab.give("lab", "read")
    else:
        await lab.take((await lab.grants())[0])

    assert not allows(lambda: etl.write(lab.id, MARTS, "orders"))
    assert allows(lambda: etl.read(lab.id, MARTS, "orders")) == (change == "lower")


async def test_grants_are_put_back_on_what_was_created_again(lab: Lab, runs: Runs) -> None:
    await lab.give("lab.ops.orders", to="person")
    await lab.give("lab.ops.recent", to="person")
    etl, max_ = await lab.signed_in(), await lab.signed_in("person", Access.READ)
    run_id = await runs.start()
    recreate(lab, etl.subject)
    etl.drop(lab.id, OPS, "recent")
    etl.create_view(lab.id, OPS, "recent")
    assert not allows(lambda: max_.read(lab.id, OPS, "orders"))

    await runs.end(run_id)

    max_.read(lab.id, OPS, "orders")
    max_.read(lab.id, OPS, "recent")
    assert not allows(lambda: max_.read(lab.id, OPS, "items"))
    assert not allows(lambda: max_.write(lab.id, OPS, "orders"))


async def test_waiting_grants_start_to_work(lab: Lab, runs: Runs) -> None:
    for on in ("lab.marts", "lab.ops.new", "lab.ops.never"):
        await lab.give(on, to="person")
    run_id = await runs.start()
    etl, max_ = await lab.signed_in(), await lab.signed_in("person", Access.READ)
    # The catalog server compares names without case.
    etl.create_namespace(lab.id, ("Marts",))
    etl.create_table(lab.id, make_table(("Marts",)))
    etl.create_table(lab.id, make_table(OPS, "New"))

    await runs.end(run_id)

    max_.read(lab.id, ("Marts",), "orders")
    max_.read(lab.id, OPS, "New")
    states = {(g["object"]["table"]): g["state"] for g in await lab.grants()}
    assert (states["new"], states["never"]) == ("applied", "waiting_for_object")


async def test_a_table_swapped_with_another_leaves_its_grants_on_the_name(
    lab: Lab, runs: Runs
) -> None:
    """As dbt replaces a table: builds a new one, then swaps the names. The old one stays here,
    under a name that has a grant of its own."""
    await lab.give("lab.ops.orders", to="person")
    await lab.give("lab.ops.backup", to="all_people")
    run_id = await runs.start()
    etl, max_ = await lab.signed_in(), await lab.signed_in("person", Access.READ)
    etl.create_table(lab.id, make_table(OPS, "tmp"))
    lab.server.rename(lab.id, OPS, "orders", "backup")
    lab.server.rename(lab.id, OPS, "tmp", "orders")
    await runs.end(run_id)
    max_.read(lab.id, OPS, "orders")
    max_.read(lab.id, OPS, "backup")  # as one of all people

    (grant,) = (g for g in await lab.grants() if g["object"]["table"] == "backup")
    await lab.take(grant)

    max_.read(lab.id, OPS, "orders")
    assert not allows(lambda: max_.read(lab.id, OPS, "backup"))


async def test_a_dropped_table_leaves_its_grant_waiting(lab: Lab, runs: Runs) -> None:
    await lab.give("lab.ops.orders", to="person")
    run_id = await runs.start()
    (await lab.signed_in()).drop(lab.id, OPS, "orders")

    await runs.end(run_id)

    assert {g["object"]["table"]: g["state"] for g in await lab.grants()} == {
        None: "applied",
        "orders": "waiting_for_object",
    }


async def test_only_new_objects_are_looked_at(lab: Lab, runs: Runs, session: AsyncSession) -> None:
    for number in range(50):
        lab.server.add_table(lab.id, make_table(OPS, f"old_{number}"))
    await lab.give("lab.ops.items", to="person")
    await runs.end(await runs.start())
    etl = await lab.signed_in()

    lab.server.access_changes.clear()
    await runs.end(await runs.start())
    assert lab.server.access_changes == []

    run_id = await runs.start()
    recreate(lab, etl.subject)
    await runs.end(run_id)
    place = await lab.server.find_object(lab.id, OPS, "orders")
    assert lab.server.access_changes == [place]
    # What is gone is forgotten.
    checked = set(await session.scalars(select(CheckedObject.place)))
    assert checked == (await lab.server.list_objects(lab.id)).keys()


async def test_the_catalogs_its_account_may_write_are_checked(
    lab: Lab, runs: Runs, session: AsyncSession
) -> None:
    ids = {}
    for name in ("shop", "team", "raw", "closed"):
        body = {"display_name": name, "sql_name": name, "all_people_read": False}
        created = await lab.client.post(f"{PROJECT}/catalogs", json=body)
        ids[name] = uuid.UUID(created.json()["id"])
        lab.server.add_table(ids[name], make_table(OPS))
    await lab.give("shop.ops", "write")
    await lab.group("loaders", "service_account")
    await lab.give("team.ops", "write", "loaders")
    await lab.give("raw", "read")

    await runs.end(await runs.start())

    checked = await session.scalars(select(CheckedObject.catalog_id).distinct())
    assert set(checked) == {lab.id, ids["shop"], ids["team"]}


async def test_a_script_without_a_catalog_is_checked_in_those_its_account_may_write(
    lab: Lab, runs: Runs, session: AsyncSession
) -> None:
    await lab.give("lab.ops.orders", to="person")
    file = {"path": "report.py", "content": ""}
    await lab.client.post(f"{PROJECT}/workspaces/@Shared/files", json=file)
    code = {"kind": "workspace", "workspace_id": "@Shared", "main": "report.py"}
    script = {"code": code, "run_as_id": "@etl"}
    job = {"display_name": "report", "script": script}
    created = await lab.client.post(f"{PROJECT}/jobs", json=job)
    assert created.status_code == 201, created.text
    queued = await lab.client.post(f"{PROJECT}/jobs/@report/runs")
    await runs.orchestrator.claimed_spec(queued.json()["id"])
    recreate(lab, (await lab.signed_in()).subject)

    await runs.end(queued.json()["id"])

    assert lab.server.owners == {}
    (await lab.signed_in("person", Access.READ)).read(lab.id, OPS, "orders")
    checked = await session.scalars(select(CheckedObject.catalog_id).distinct())
    assert set(checked) == {lab.id}


async def test_a_run_that_lost_write_meanwhile_still_leaves_readers_their_access(
    lab: Lab, runs: Runs
) -> None:
    await lab.give("lab.ops.orders", to="person")
    run_id = await runs.start()
    recreate(lab, (await lab.signed_in()).subject)
    await lab.take(next(g for g in await lab.grants() if g["access"] == "write"))

    await runs.end(run_id)

    (await lab.signed_in("person", Access.READ)).read(lab.id, OPS, "orders")


async def test_a_run_starts_after_the_check_of_the_one_before(lab: Lab, runs: Runs) -> None:
    """A job's after trigger starts it at once, and it may read what that one made."""
    created = await lab.client.post(f"{PROJECT}/service-accounts", json={"name": "report"})
    assert created.status_code == 201
    await give(lab.client, "report", "write", "lab.ops")
    await runs.add("report", "report")
    await give(lab.client, "report", "read", "lab.raw.events")
    first = await runs.start()
    etl = await lab.signed_in()
    etl.drop(lab.id, ("raw",), "events")
    etl.create_table(lab.id, make_table(("raw",), "events"))
    await runs.orchestrator.finish(first, RunStatus.SUCCEEDED)

    await runs.start("report")

    report = (await runs.session.scalars(select(User).where(User.name == "report"))).one()
    project_id = (await runs.session.scalars(select(Project.id))).one()
    subject = f"project:{project_id}:sa:{report.id}:write"
    lab.server.signed_in(subject).read(lab.id, ("raw",), "events")


async def test_a_failed_check_is_done_later_and_holds_up_no_run(lab: Lab, runs: Runs) -> None:
    run_id = await runs.start()
    (await lab.signed_in()).create_table(lab.id, make_table(OPS, "new"))
    await runs.orchestrator.finish(run_id, RunStatus.FAILED)
    lab.server.fail = True

    assert not await runs.check()
    await runs.start()
    assert lab.server.owners != {}

    lab.server.fail = False
    assert await runs.check()
    assert lab.server.owners == {}


class SlowCatalogServer(FakeCatalogServer):
    """Lets other checks go on while it lists, and counts how many list at once."""

    def __init__(self) -> None:
        super().__init__()
        self.listing = self.most_at_once = 0

    async def list_objects(self, catalog_id: uuid.UUID) -> dict[str, tuple[Namespace, str | None]]:
        self.listing += 1
        self.most_at_once = max(self.most_at_once, self.listing)
        await anyio.sleep(0.2)
        self.listing -= 1
        return await super().list_objects(catalog_id)


async def test_two_checks_at_once_take_turns(open_db: OpenDb) -> None:
    server = SlowCatalogServer()
    async with open_db() as session:
        project = Project(display_name="Sales", status=ProjectStatus.ACTIVE)
        session.add(project)
        await session.flush()
        lab = Catalog(
            project_id=project.id,
            display_name="lab",
            sql_name="lab",
            bucket="lab",
            status=CatalogStatus.ACTIVE,
        )
        etl = User(name="etl", project_id=project.id)
        session.add_all([lab, etl])
        await session.flush()
        session.add(ProjectMember(project_id=project.id, user_id=etl.id, role=ProjectRole.MEMBER))
        await session.flush()
        session.add(
            Grant(
                project_id=project.id,
                catalog_id=lab.id,
                user_id=etl.id,
                access=Access.WRITE,
            )
        )
        nightly = Transformation(
            project_id=project.id,
            display_name="nightly",
            catalog_id=lab.id,
            namespace="ops",
            run_as_id=etl.id,
            transformation_kind="dbt",
            settings={},
            code={},
        )
        session.add(nightly)
        await session.flush()
        for _ in range(2):
            ended = func.now()
            session.add(
                Run(
                    target_id=nightly.id,
                    run_as_id=etl.id,
                    status=RunStatus.SUCCEEDED,
                    started_at=ended,
                    finished_at=ended,
                )
            )
        await session.commit()
    server.projects, server.catalogs = {project.id: "sales"}, {lab.id: "lab"}
    subject = f"project:{project.id}:sa:{etl.id}:write"
    server.create_as(subject, lab.id, OPS)

    async with anyio.create_task_group() as checks:
        for _ in range(3):
            checks.start_soon(partial(check_ended_runs, open_db, server, login_enabled=False))

    assert server.owners == {}
    # The first did it all, and the others found nothing left.
    assert (server.most_at_once, len(server.access_changes)) == (1, 1)
    async with open_db() as session:
        assert set(await session.scalars(select(Run.access_checked))) == {True}
