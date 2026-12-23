"""Jobs that run a Python file or a notebook of their own. Who sees what of their runs is
also tested in runs/test_details, and the check after their runs in grants/test_after_runs."""

import json
from contextlib import nullcontext
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jsonschema
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.deps import get_principal
from control_plane.environments import requirements
from control_plane.environments.models import Environment, EnvironmentStatus
from control_plane.environments.service import delete_unused as delete_unused_environments
from control_plane.jobs.models import Job, JobTrigger
from control_plane.ports import ObjectStorageError
from control_plane.runs.models import Run, RunCause, RunLog, RunStatus
from control_plane.scripts.models import Script
from control_plane.sealing import SecretBox
from control_plane.targets.models import Target
from control_plane.users.admission import principal_of
from control_plane.users.models import User
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.workspaces.blobs import delete_unused_blobs
from control_plane.workspaces.models import Workspace, WorkspaceBlob
from tests.conftest import FakeOrchestrator, FakeRunOutputStorage, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
JOBS = f"{PROJECT}/jobs"
REPORT = f"{JOBS}/@report"
# The JSON Schema the Python runner exports (python-runner --print-schema).
SPEC_SCHEMA = Path(__file__).resolve().parents[3] / "runners" / "python" / "spec.schema.json"

CODE = {"kind": "workspace", "workspace_id": "@Shared", "folder": "reports", "main": "daily.py"}
SCRIPT: dict[str, Any] = {"code": CODE, "run_as_id": "@etl"}
DEFAULT = {"catalog": "lab", "namespace": "analytics"}
GIT = {
    "kind": "git",
    "url": "https://git.example.com/jobs.git",
    "ref": "main",
    "username": None,
    "main": "reports/daily.py",
}
TOKEN = "glpat-s3cret"
DAY = {"name": "day", "type": "date", "value": "2026-12-19"}
LIMIT = {"name": "limit", "type": "integer", "value": 100}
RATIO = {"name": "ratio", "type": "number", "value": 0.5}
DRY_RUN = {"name": "dry_run", "type": "boolean", "value": False}
LABEL = {"name": "label", "type": "string", "value": "nightly"}
FILES = {
    "reports/daily.py": "import helpers\n",
    "reports/daily.ipynb": '{"cells": [], "metadata": {}, "nbformat": 4, "nbformat_minor": 5}',
    "reports/helpers.py": "",
    "other/a.py": "",
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab, dbt transformation mart and FILES in its shared
    workspace. Service account etl has no grant."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await client.post(f"{PROJECT}/service-accounts", json={"name": "etl"})
    for path, content in FILES.items():
        await add_file(client, path, content)
    mart = {
        "display_name": "mart",
        "kind": "dbt",
        "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
        "catalog": "lab",
        "namespace": "mart",
        "run_as_id": "@etl",
    }
    created = await client.post(f"{PROJECT}/transformations", json=mart)
    assert created.status_code == 201, created.text


async def add_file(client: httpx.AsyncClient, path: str, content: str) -> None:
    added = await client.post(
        f"{PROJECT}/workspaces/@Shared/files", json={"path": path, "content": content}
    )
    assert added.status_code == 201, added.text


async def ask(
    client: httpx.AsyncClient, script: dict[str, Any] | None = None, **job: Any
) -> httpx.Response:
    """Asks for job report, with these changes to its script."""
    body = {"display_name": "report", "script": SCRIPT | (script or {})}
    return await client.post(JOBS, json=body | job)


async def create(
    client: httpx.AsyncClient, script: dict[str, Any] | None = None, **job: Any
) -> dict[str, Any]:
    response = await ask(client, script, **job)
    assert response.status_code == 201, response.text
    return response.json()


async def change(client: httpx.AsyncClient, **changes: Any) -> dict[str, Any]:
    response = await client.patch(REPORT, json=changes)
    assert response.status_code == 200, response.text
    return response.json()


async def publish(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(f"{REPORT}/versions")
    assert response.status_code == 201, response.text
    return response.json()


async def save(client: httpx.AsyncClient, path: str, content: str) -> None:
    """Replaces a file of the shared workspace."""
    file = f"{PROJECT}/workspaces/@Shared/files"
    revision = (await client.get(file, params={"path": path})).json()["revision"]
    body = {"content": content, "revision": revision}
    saved = await client.put(file, params={"path": path}, json=body)
    assert saved.status_code == 200, saved.text


async def ran(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, run_id: str | None = None
) -> dict[str, Any]:
    """The spec of a run of job report, or of this waiting one, which then succeeds."""
    run_id = run_id or (await start(client))["id"]
    spec = (await orchestrator.claimed_spec(run_id))["spec"]
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)
    return spec


def after(kind: str, name: str) -> list[dict[str, Any]]:
    return [{"kind": "after", "target": {"kind": kind, "id": f"@{name}"}}]


async def start(client: httpx.AsyncClient, **values: Any) -> dict[str, Any]:
    body = {"parameters": values} if values else None
    response = await client.post(f"{REPORT}/runs", json=body)
    assert response.status_code == 202, response.text
    return response.json()


async def triggered(session: AsyncSession, cause: RunCause, **fields: Any) -> UUID:
    """Queues a run of job report as the orchestrator does."""
    job = (await session.scalars(select(Job))).one()
    fields = {"parameters": job.parameters} | fields
    run = Run(target_id=job.target_id, job_id=job.id, cause=cause, **fields)
    session.add(run)
    await session.commit()
    return run.id


# --- Making one --------------------------------------------------------------------------


async def test_a_job_is_made_with_its_script(client: httpx.AsyncClient) -> None:
    trigger = {"kind": "schedule", "cron": "0 2 * * *"}

    job = await create(client, DEFAULT, parameters=[DAY, LIMIT], triggers=[trigger], retries=2)

    shared = (await client.get(f"{PROJECT}/workspaces/@Shared")).json()
    accounts = (await client.get(f"{PROJECT}/service-accounts")).json()
    assert job["target"] == {"kind": "script", "id": job["id"], "display_name": "report"}
    assert job["script"] == {
        "code": CODE | {"workspace_id": shared["id"]},
        "code_location": "Shared/reports/daily.py",
        "has_code_secret": False,
        "catalog": "lab",
        "namespace": "analytics",
        "run_as": {"id": accounts[0]["id"], "name": "etl", "enabled": True},
        "use_permission": True,
        "published_version": 1,
    }
    assert job["parameters"] == [DAY, LIMIT]
    assert (job["retries"], job["triggers"][0]["cron"]) == (2, "0 2 * * *")
    assert (await client.get(REPORT)).json() == job
    assert (await client.get(JOBS)).json() == [job]


async def test_neither_a_default_nor_parameters_are_needed(client: httpx.AsyncClient) -> None:
    job = await create(client)

    assert (job["script"]["catalog"], job["script"]["namespace"]) == (None, None)
    assert job["parameters"] == []


async def test_making_it_publishes_version_1(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client)

    version = (await session.scalars(select(TargetVersion))).one()
    files = await session.scalars(select(TargetVersionFile.path).order_by(TargetVersionFile.path))
    assert (version.number, version.folder, version.main) == (1, "reports", "daily.py")
    assert files.all() == ["daily.ipynb", "daily.py", "helpers.py"]


async def test_the_whole_workspace_can_be_published(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    job = await create(client, {"code": CODE | {"folder": "", "main": "reports/daily.py"}})

    assert job["script"]["code_location"] == "Shared/reports/daily.py"
    assert await session.scalar(select(func.count(TargetVersionFile.path))) == len(FILES)


@pytest.mark.parametrize(
    ("job", "problem"),
    [
        ({"script": None}, "A job runs either a target or a script: give one of them"),
        (
            {"target": {"kind": "transformation", "id": "@mart"}},
            "A job runs either a target or a script: give one of them",
        ),
        (
            {"script": SCRIPT | {"code": CODE | {"main": "daily.sql"}}},
            "The main file must be a Python file (.py) or a notebook (.ipynb)",
        ),
        (
            {"script": SCRIPT | {"catalog": "lab"}},
            "A default catalog and a default namespace go together",
        ),
        (
            {"script": SCRIPT | {"namespace": "analytics"}},
            "A default catalog and a default namespace go together",
        ),
        (
            {"parameters": {"day": "2026-12-19"}},
            "The parameters of a script are a list of name, type and value",
        ),
        ({"parameters": [DAY, DAY]}, "Two parameters have the same name"),
        ({"parameters": [DAY | {"name": "Day"}]}, "String should match pattern"),
        ({"parameters": [DAY | {"type": "datetime"}]}, "Input should be 'string', 'integer'"),
        ({"parameters": [{"name": "day", "type": "date"}]}, "Field required"),
        (
            {"parameters": [DAY | {"value": "19-12-2026"}]},
            "day: expected a date, as in 2026-12-31",
        ),
        ({"parameters": [LIMIT | {"value": "100"}]}, "limit: expected a whole number"),
        ({"parameters": [LIMIT | {"value": True}]}, "limit: expected a whole number"),
    ],
)
async def test_what_does_not_fit_is_rejected(
    client: httpx.AsyncClient, job: dict[str, Any], problem: str
) -> None:
    body = {"display_name": "report", "script": SCRIPT} | job

    response = await client.post(JOBS, json=body)

    assert response.status_code == 422
    assert problem in response.json()["detail"][0]["msg"]


async def test_only_a_script_has_a_list_of_parameters(client: httpx.AsyncClient) -> None:
    mart = {"kind": "transformation", "id": "@mart"}

    response = await client.post(
        JOBS, json={"display_name": "nightly", "target": mart, "parameters": [DAY]}
    )

    assert response.status_code == 422
    assert "Only the parameters of a script are a list" in response.json()["detail"][0]["msg"]


async def test_the_code_is_in_a_shared_workspace(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    private = (
        await session.scalars(select(Workspace).where(Workspace.user_id.is_not(None)))
    ).first()
    assert private is not None

    for id_ in (private.short_id, "0" * 12):
        refused = await ask(client, {"code": CODE | {"workspace_id": id_}})
        assert (refused.status_code, refused.json()["detail"]) == (
            400,
            f"Project 'sales' has no shared workspace '{id_}'",
        )


async def saved(session: AsyncSession) -> int:
    """How many rows the jobs, targets, versions and environments have, beside mart."""
    counts = [
        await session.scalar(select(func.count()).select_from(model))
        for model in (Job, Target, TargetVersion, Environment)
    ]
    return sum(count or 0 for count in counts) - 1


@pytest.mark.parametrize(
    ("script", "reason"),
    [
        (
            {"code": CODE | {"main": "weekly.py"}},
            "The main file weekly.py is not in folder reports of workspace 'Shared'",
        ),
        ({"code": CODE | {"folder": "packages", "main": "a.py"}}, "requirements.txt cannot be"),
        ({"code": CODE | {"folder": "options", "main": "a.py"}}, "requirements.txt, line 1: "),
        ({"catalog": "nope", "namespace": "a"}, "Project 'sales' has no catalog 'nope'"),
        ({"run_as_id": "0" * 12}, f"Project 'sales' has no service account '{'0' * 12}'"),
    ],
)
async def test_without_code_that_can_be_published_nothing_is_saved(
    client: httpx.AsyncClient,
    session: AsyncSession,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    script: dict[str, Any],
    reason: str,
) -> None:
    # An empty folder in place of PyPI.
    monkeypatch.setattr(requirements, "INDEX", ["--no-index", "--find-links", str(tmp_path)])
    for path in ("packages/a.py", "options/a.py"):
        await add_file(client, path, "")
    await add_file(client, "packages/requirements.txt", "alpha\n")
    await add_file(client, "options/requirements.txt", "-r other.txt\n")

    refused = await ask(client, script)

    assert refused.status_code == 400
    assert refused.json()["detail"].startswith(reason)
    assert await saved(session) == 0
    # Its name is still free.
    await create(client)


async def test_a_file_changed_meanwhile_is_refused(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def slowly(_wanted: Any) -> str:
        path = {"path": "reports/requirements.txt"}
        assert (await client.delete(shared, params=path)).status_code == 204
        return "alpha==1.0\n"

    shared = f"{PROJECT}/workspaces/@Shared/files"
    monkeypatch.setattr(requirements, "resolve", slowly)
    await add_file(client, "reports/requirements.txt", "alpha\n")

    refused = await ask(client)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "requirements.txt changed while its packages were resolved: try again",
    )


async def test_names_of_jobs_are_unique(client: httpx.AsyncClient) -> None:
    await create(client)

    again = await ask(client, display_name="Report")

    assert (again.status_code, again.json()["detail"]) == (
        409,
        "Another job is named 'report': choose another name",
    )


async def test_a_script_belongs_to_one_job(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await create(client)

    job = (await session.scalars(select(Job))).one()
    second = await client.post(
        JOBS, json={"display_name": "again", "target": {"kind": "script", "id": "@report"}}
    )

    assert job.id == job.target_id
    assert (second.status_code, second.json()["detail"]) == (
        400,
        "Job 'report' has a script that no other job can run",
    )


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("mart", {"catalog_id": None, "namespace": None}),
        ("mart", {"catalog_id": None}),
        ("report", {"catalog_id": None}),
        ("report", {"namespace": None}),
    ],
)
async def test_the_database_keeps_catalog_and_namespace_together(
    client: httpx.AsyncClient, session: AsyncSession, name: str, values: dict[str, None]
) -> None:
    await create(client, DEFAULT)
    change = update(Target).execution_options(synchronize_session=False)

    with pytest.raises(IntegrityError, match="ck_targets_catalog_and_namespace"):
        async with session.begin_nested():
            await session.execute(change.where(Target.display_name == name).values(**values))
    # A script needs neither.
    neither = {"catalog_id": None, "namespace": None}
    await session.execute(change.where(Target.display_name == "report").values(**neither))


# --- Changing it -------------------------------------------------------------------------


async def test_a_script_keeps_the_name_of_its_job(client: httpx.AsyncClient) -> None:
    report = await create(client, parameters=[DAY])
    await create(client, display_name="summary", triggers=after("script", "report"))

    job = await change(client, display_name="weekly", retries=1)

    assert (job["id"], job["display_name"]) == (report["id"], "weekly")
    assert job["target"] == report["target"] | {"display_name": "weekly"}
    assert (job["retries"], job["parameters"]) == (1, [DAY])
    summary = (await client.get(f"{JOBS}/@summary")).json()
    assert summary["triggers"][0]["target"] == job["target"]


async def test_settings_count_from_the_next_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await client.post(f"{PROJECT}/service-accounts", json={"name": "reporter"})
    await create(client, parameters=[DAY])
    waiting = (await start(client))["id"]

    job = await change(
        client, script=DEFAULT | {"run_as_id": "@reporter"}, parameters=[LIMIT], retries=1
    )

    assert (job["script"]["catalog"], job["script"]["namespace"]) == ("lab", "analytics")
    assert (job["script"]["run_as"]["name"], job["parameters"]) == ("reporter", [LIMIT])
    assert job["script"]["published_version"] == 1
    # Asked for before: it has the parameters of then, and the rest of when it starts.
    first = await ran(client, orchestrator, waiting)
    second = await ran(client, orchestrator)
    assert (first["parameters"], second["parameters"]) == ([DAY], [LIMIT])
    assert [s["spark"]["default_catalog"] for s in (first, second)] == ["lab", "lab"]
    runs = (await client.get(f"{REPORT}/runs")).json()
    assert [run["run_as"]["name"] for run in runs] == ["reporter", "reporter"]


async def test_the_default_changes_and_goes_as_a_whole(client: httpx.AsyncClient) -> None:
    await create(client, DEFAULT)

    moved = await change(client, script={"namespace": "mart"})
    halves = [
        await client.patch(REPORT, json={"script": half})
        for half in ({"catalog": None}, {"namespace": None})
    ]
    unknown = await client.patch(REPORT, json={"script": {"catalog": "nope"}})
    gone = await change(client, script={"catalog": None, "namespace": None})
    half = await client.patch(REPORT, json={"script": {"catalog": "lab"}})

    assert (moved["script"]["catalog"], moved["script"]["namespace"]) == ("lab", "mart")
    for refused in (*halves, half):
        assert (refused.status_code, refused.json()["detail"]) == (
            400,
            "A default catalog and a default namespace go together",
        )
    assert unknown.status_code == 400
    assert (gone["script"]["catalog"], gone["script"]["namespace"]) == (None, None)


async def reports(client: httpx.AsyncClient) -> str:
    """Shared workspace Reports, with a file of the same name as that of job report."""
    body = {"display_name": "Reports", "private": False}
    added = await client.post(f"{PROJECT}/workspaces", json=body)
    workspace = f"{PROJECT}/workspaces/{added.json()['id']}"
    file = {"path": "reports/daily.py", "content": "import pandas\n"}
    assert (await client.post(f"{workspace}/files", json=file)).status_code == 201
    return workspace


@pytest.mark.parametrize(
    ("code", "main", "files"),
    [
        ({"main": "daily.ipynb"}, "daily.ipynb", {"daily.py", "daily.ipynb", "helpers.py"}),
        ({"folder": "other", "main": "a.py"}, "a.py", {"a.py"}),
        ({"folder": "", "main": "other/a.py"}, "other/a.py", set(FILES)),
        ({"workspace_id": "@Reports"}, "daily.py", {"daily.py"}),
    ],
)
async def test_another_file_runs_from_the_next_publish(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    code: dict[str, str],
    main: str,
    files: set[str],
) -> None:
    await reports(client)
    await create(client)
    before = await ran(client, orchestrator)

    job = await change(client, script={"code": CODE | code})
    changes = (await client.get(f"{REPORT}/changes")).json()
    unpublished = await ran(client, orchestrator)
    version = await publish(client)
    published = await ran(client, orchestrator)

    assert (job["script"]["code"]["main"], job["script"]["published_version"]) == (main, 1)
    assert (changes["version"], changes["location_changed"]) == (1, True)
    assert (unpublished["main"], unpublished["code"]) == (before["main"], before["code"])
    assert (version["number"], version["main"]) == (2, main)
    assert (published["main"], published["code"]["version"]) == (main, 2)
    assert published["code"]["files"].keys() == files
    runs = (await client.get(f"{REPORT}/runs")).json()
    assert [run["main_file"] for run in runs] == [main, "daily.py", "daily.py"]


async def test_edits_wait_for_the_next_publish(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await save(client, "reports/daily.py", "import helpers as h\n")
    await add_file(client, "reports/more.py", "")

    changes = (await client.get(f"{REPORT}/changes")).json()
    old = await ran(client, orchestrator)
    published = await publish(client)
    again = await client.post(f"{REPORT}/versions")
    new = await ran(client, orchestrator)

    assert (changes["changed"], changes["added"], changes["removed"]) == (
        ["daily.py"],
        ["more.py"],
        [],
    )
    assert old["code"]["files"]["daily.py"] == FILES["reports/daily.py"]
    assert new["code"]["files"]["daily.py"] == "import helpers as h\n"
    assert (again.status_code, again.json()["detail"]) == (409, "Nothing changed since version 2")
    versions = (await client.get(f"{REPORT}/versions")).json()
    assert [version["number"] for version in versions] == [2, 1]
    assert versions[0] == published
    first = (await client.get(f"{REPORT}/versions/1")).json()
    assert [file["path"] for file in first["files"]] == ["daily.ipynb", "daily.py", "helpers.py"]
    missing = await client.get(f"{REPORT}/versions/3")
    assert (missing.status_code, missing.json()["detail"]) == (404, "Job 'report' has no version 3")


async def test_a_file_that_is_not_there_cannot_be_published(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await change(client, script={"code": CODE | {"main": "weekly.py"}})

    refused = await client.post(f"{REPORT}/versions")

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "The main file weekly.py is not in folder reports of workspace 'Shared'",
    )
    assert (await ran(client, orchestrator))["main"] == "daily.py"


@pytest.mark.parametrize(
    ("changes", "status", "problem"),
    [
        (
            {"script": {"code": GIT}},
            400,
            "Where the code of Job 'report' comes from is fixed: make another job to move from "
            "workspace to git",
        ),
        ({"target": {"kind": "transformation", "id": "@mart"}}, 422, "Extra inputs are not"),
        (
            {"script": {"code": CODE | {"main": "daily.sql"}}},
            422,
            "The main file must be a Python file (.py) or a notebook (.ipynb)",
        ),
        (
            {"script": {"code": CODE | {"workspace_id": "0" * 12}}},
            400,
            f"Project 'sales' has no shared workspace '{'0' * 12}'",
        ),
        ({"script": {"code_secret": "glpat-x"}}, 400, "Code from a workspace takes no secret"),
        (
            {"parameters": {"day": "2026-12-19"}},
            400,
            "The parameters of Job 'report' are a list of name, type and value",
        ),
        ({"parameters": [DAY, DAY]}, 422, "Two parameters have the same name"),
    ],
)
async def test_what_a_job_with_a_script_cannot_become(
    client: httpx.AsyncClient, changes: dict[str, Any], status: int, problem: str
) -> None:
    job = await create(client, parameters=[DAY])

    refused = await client.patch(REPORT, json=changes)

    assert refused.status_code == status
    assert problem in str(refused.json()["detail"])
    assert (await client.get(REPORT)).json() == job


async def test_only_a_script_is_changed_and_published_with_its_job(
    client: httpx.AsyncClient,
) -> None:
    mart = {"kind": "transformation", "id": "@mart"}
    await client.post(JOBS, json={"display_name": "nightly", "target": mart})
    nightly = f"{JOBS}/@nightly"

    refused = [
        await client.patch(nightly, json={"script": {"run_as_id": "@etl"}}),
        await client.post(f"{nightly}/versions"),
        await client.get(f"{nightly}/versions"),
        await client.get(f"{nightly}/versions/1"),
        await client.get(f"{nightly}/changes"),
    ]
    listed = await client.patch(nightly, json={"parameters": [DAY]})

    for response in refused:
        assert (response.status_code, response.json()["detail"]) == (
            400,
            "Job 'nightly' runs Transformation 'mart': it has no script of its own",
        )
    assert (listed.status_code, listed.json()["detail"]) == (
        400,
        "Transformation 'mart' takes no list of parameters: only a script does",
    )


# --- Deleting it, and what it uses -------------------------------------------------------


async def test_a_job_goes_with_everything_of_its_script(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def resolve(_wanted: Any) -> str:
        return "alpha==1.0\n"

    monkeypatch.setattr(requirements, "resolve", resolve)
    await create(client, {"code": CODE | {"main": "daily.ipynb"}})
    await create(client, display_name="summary", triggers=[])
    ended = (await start(client))["id"]
    await orchestrator.claimed_spec(ended)
    await orchestrator.log(ended, "42 rows\n")
    run = await session.get_one(Run, UUID(ended))
    await run_outputs.put(run.target_id, run.id, b"{}")
    await orchestrator.finish(ended, RunStatus.SUCCEEDED)
    waiting = (await start(client))["id"]
    await add_file(client, "reports/requirements.txt", "alpha\n")
    await publish(client)
    await change(client, triggers=[{"kind": "schedule", "cron": "@daily"}])

    deleted = await client.delete(REPORT)

    assert deleted.status_code == 204, deleted.text
    assert (await client.get(REPORT)).status_code == 404
    for run_id in (ended, waiting):
        assert (await client.get(f"{PROJECT}/runs/{run_id}")).status_code == 404
    left = {
        model: await session.scalar(select(func.count()).select_from(model))
        for model in (Run, RunLog, JobTrigger, TargetVersion, Job)
    }
    # Version 1 of the other job, which stays.
    assert left == {Run: 0, RunLog: 0, JobTrigger: 0, TargetVersion: 1, Job: 1}
    assert run_outputs.outputs == {}
    # Its content and packages go once nothing else uses them.
    await client.delete(f"{JOBS}/@summary")
    await client.delete(f"{PROJECT}/workspaces/@Shared/folders", params={"path": "reports"})
    await client.delete(f"{PROJECT}/workspaces/@Shared/folders", params={"path": "other"})
    await session.execute(update(WorkspaceBlob).values(used_at=func.now() - text("interval '1 d'")))
    await delete_unused_blobs(lambda: nullcontext(session), [TargetVersionFile.hash])
    packages = await delete_unused_environments(
        lambda: nullcontext(session), [TargetVersion.environment_hash]
    )
    assert packages == 1
    assert await session.scalar(select(func.count()).select_from(WorkspaceBlob)) == 0


async def test_a_job_stays_while_its_script_runs(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    going = (await start(client))["id"]
    await orchestrator.claim(going)
    waiting = (await start(client))["id"]

    refused = await client.delete(REPORT)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Job 'report' has a run in progress: wait for it to end",
    )
    assert (await client.get(f"{PROJECT}/runs/{waiting}")).json()["status"] == "queued"
    await orchestrator.finish(going, RunStatus.SUCCEEDED)
    assert (await client.delete(REPORT)).status_code == 204


async def test_a_job_stays_while_another_runs_after_it(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, display_name="summary", triggers=after("script", "report"))

    refused = await client.delete(REPORT)
    await client.patch(f"{JOBS}/@summary", json={"triggers": []})
    deleted = await client.delete(REPORT)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Job 'report' starts jobs summary: remove their after triggers on it first",
    )
    assert deleted.status_code == 204
    assert [job["display_name"] for job in (await client.get(JOBS)).json()] == ["summary"]


async def test_a_job_stays_when_its_outputs_cannot_be_deleted(
    client: httpx.AsyncClient,
    run_outputs: FakeRunOutputStorage,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail(_target_id: UUID) -> None:
        raise ObjectStorageError("Object storage is unreachable")

    job = await create(client)
    with monkeypatch.context() as patch:
        patch.setattr(run_outputs, "delete_target", fail)
        failed = await client.delete(REPORT)

    assert failed.status_code == 502
    assert (await client.get(REPORT)).json() == job
    assert (await client.delete(REPORT)).status_code == 204


async def test_a_job_outlives_its_default_catalog(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
) -> None:
    mart = {"kind": "transformation", "id": "@mart"}
    await client.post(JOBS, json={"display_name": "nightly", "target": mart})
    job = await create(client, DEFAULT | {"code": CODE | {"main": "daily.ipynb"}})
    run_id = (await start(client))["id"]
    await orchestrator.claimed_spec(run_id)
    await orchestrator.finish(run_id, RunStatus.SUCCEEDED)
    run = await session.get_one(Run, UUID(run_id))
    await run_outputs.put(run.target_id, run.id, b"{}")

    deleted = await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})
    # Each request has a session of its own, but in tests.
    session.expunge_all()

    assert deleted.status_code == 204, deleted.text
    kept = job["script"] | {"catalog": None, "namespace": None}
    assert (await client.get(JOBS)).json() == [job | {"script": kept}]
    assert (await client.get(f"{PROJECT}/transformations")).json() == []
    assert (await client.get(f"{PROJECT}/runs/{run_id}/output")).status_code == 200
    spec = await ran(client, orchestrator)
    assert (spec["spark"]["default_catalog"], spec["spark"]["default_namespace"]) == (None, None)


async def test_a_workspace_with_the_code_of_a_job_stays(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    workspace = await reports(client)
    await create(client, {"code": CODE | {"workspace_id": "@Reports"}})

    refused = await client.delete(workspace)
    await change(client, script={"code": CODE})
    deleted = await client.delete(workspace)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Workspace 'Reports' holds the code of Job 'report': give them code from elsewhere, or "
        "delete them, first",
    )
    # What it published stays, and runs on.
    assert deleted.status_code == 204, deleted.text
    assert (await ran(client, orchestrator))["code"]["files"] == {"daily.py": "import pandas\n"}


async def test_a_project_is_deleted_with_a_script_without_a_catalog(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
) -> None:
    await create(client, {"code": CODE | {"main": "daily.ipynb"}})
    run_id = (await start(client))["id"]
    await orchestrator.claimed_spec(run_id)
    run = await session.get_one(Run, UUID(run_id))
    await run_outputs.put(run.target_id, run.id, b"{}")
    lab = await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})

    gone = await client.delete(PROJECT, params={"confirm_name": "sales"})

    assert (lab.status_code, gone.status_code) == (204, 204), gone.text
    assert await session.scalar(select(func.count()).select_from(Target)) == 0
    assert run_outputs.outputs == {}


# --- Its runs ----------------------------------------------------------------------------


@pytest.mark.parametrize("main", ["daily.py", "daily.ipynb"])
@pytest.mark.parametrize("default", [DEFAULT, {}])
async def test_the_spec_matches_the_python_runner_contract(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, main: str, default: dict[str, str]
) -> None:
    job = await create(client, default | {"code": CODE | {"main": main}}, parameters=[DAY, LIMIT])
    run = await start(client)

    body = await orchestrator.claimed_spec(run["id"])

    spec = body["spec"]
    jsonschema.validate(spec, json.loads(SPEC_SCHEMA.read_text(encoding="utf-8")))
    assert (body["runner"], body["internet"], body["environment"]) == ("python", "fetch", None)
    assert spec["target"].startswith("script_")
    assert spec["target"].endswith(job["id"])
    assert spec["main"] == main
    assert (spec["code"]["kind"], spec["code"]["version"]) == ("workspace", 1)
    assert spec["code"]["files"].keys() == {"daily.py", "daily.ipynb", "helpers.py"}
    assert spec["code"]["files"]["daily.py"] == FILES["reports/daily.py"]
    assert spec["parameters"] == [DAY, LIMIT]
    assert [c["name"] for c in spec["spark"]["catalogs"]] == ["lab"]
    assert (spec["spark"]["default_catalog"], spec["spark"]["default_namespace"]) == (
        ("lab", "analytics") if default else (None, None)
    )
    output = "http://control-plane.test/run-outputs/v1/output" if main == "daily.ipynb" else None
    assert spec["output_uri"] == output


async def test_a_project_without_a_catalog_runs_scripts(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})

    spec = (await orchestrator.claimed_spec((await start(client))["id"]))["spec"]

    jsonschema.validate(spec, json.loads(SPEC_SCHEMA.read_text(encoding="utf-8")))
    assert spec["spark"]["catalogs"] == []


async def test_a_run_records_what_it_ran(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    job = await create(client, parameters=[DAY])
    run = await start(client)
    # Not published: the run gets the file as it was.
    file = f"{PROJECT}/workspaces/@Shared/files"
    await client.delete(file, params={"path": "reports/daily.py"})
    await orchestrator.claimed_spec(run["id"])
    await orchestrator.finish(run["id"], RunStatus.SUCCEEDED, result={"commit": None})

    read = (await client.get(f"{PROJECT}/runs/{run['id']}")).json()

    assert read["target"] == {"kind": "script", "id": job["id"], "display_name": "report"}
    assert (read["job_id"], read["cause"], read["status"]) == (job["id"], "manual", "succeeded")
    assert (read["main_file"], read["code_version"]) == ("daily.py", 1)
    assert (read["parameters"], read["run_as"]["name"]) == ([DAY], "etl")
    assert (await client.get(f"{REPORT}/runs")).json() == [read]
    of_scripts = await client.get(f"{PROJECT}/runs", params={"kind": "script"})
    assert of_scripts.json() == [read]


async def test_no_grant_is_checked_before_a_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    # etl has none, and later one that only reads the default.
    await create(client, DEFAULT)
    first = await start(client)
    await orchestrator.claimed_spec(first["id"])
    await orchestrator.finish(first["id"], RunStatus.SUCCEEDED)
    await give(client, "etl", "read", "lab")

    spec = (await orchestrator.claimed_spec((await start(client))["id"]))["spec"]

    assert spec["spark"]["default_catalog"] == "lab"


async def test_one_run_takes_other_values(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    job = await create(client, parameters=[DAY, LIMIT, RATIO, DRY_RUN, LABEL])

    run = await start(client, day="2026-12-01", ratio=2, dry_run=True, label="again")

    asked = [
        DAY | {"value": "2026-12-01"},
        LIMIT,
        RATIO | {"value": 2},
        DRY_RUN | {"value": True},
        LABEL | {"value": "again"},
    ]
    assert run["parameters"] == asked
    assert (await orchestrator.claimed_spec(run["id"]))["spec"]["parameters"] == asked
    assert (await client.get(REPORT)).json() == job


@pytest.mark.parametrize("cause", [RunCause.SCHEDULE, RunCause.AFTER, RunCause.RETRY])
async def test_a_triggered_run_runs_the_parameters_it_was_given(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    cause: RunCause,
) -> None:
    await create(client, parameters=[DAY])
    # The orchestrator copies them, from the job or from the run it tries again.
    fields = {"parameters": [DAY | {"value": "2026-12-01"}]} if cause == RunCause.RETRY else {}
    run_id = await triggered(session, cause, **fields)

    spec = (await orchestrator.claimed_spec(run_id))["spec"]

    asked = fields.get("parameters", [DAY])
    assert spec["parameters"] == asked
    assert (await client.get(f"{PROJECT}/runs/{run_id}")).json()["parameters"] == asked


@pytest.mark.parametrize(
    ("values", "problem"),
    [
        ({"month": 12}, "no parameter named month"),
        ({"day": "2026-13-01"}, "day: expected a date, as in 2026-12-31"),
        ({"limit": 7.5}, "limit: expected a whole number"),
        ({"limit": "7"}, "limit: expected a whole number"),
        ({"ratio": True}, "ratio: expected a number, as in 12.5"),
        ({"dry_run": 1}, "dry_run: expected true or false"),
        ({"label": 1}, "label: expected text"),
    ],
)
async def test_other_names_and_types_are_refused(
    client: httpx.AsyncClient, values: dict[str, Any], problem: str
) -> None:
    await create(client, parameters=[DAY, LIMIT, RATIO, DRY_RUN, LABEL])

    refused = await client.post(f"{REPORT}/runs", json={"parameters": values})

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        f"Not valid parameters for Job 'report': {problem}",
    )


async def test_other_jobs_take_no_values_for_a_run(client: httpx.AsyncClient) -> None:
    nightly = {"display_name": "nightly", "target": {"kind": "transformation", "id": "@mart"}}
    await client.post(JOBS, json=nightly)

    refused = await client.post(f"{JOBS}/@nightly/runs", json={"parameters": {"command": "run"}})
    as_set = await client.post(f"{JOBS}/@nightly/runs", json={})

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "Job 'nightly' runs Transformation 'mart' as it is set: only a job with a script takes "
        "other values for a run",
    )
    assert as_set.status_code == 202


async def test_run_waits_for_the_packages_of_the_version(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def resolve(_wanted: Any) -> str:
        return "alpha==1.0\n"

    async def built(status: EnvironmentStatus) -> None:
        await session.execute(update(Environment).values(status=status))
        await session.commit()

    monkeypatch.setattr(requirements, "resolve", resolve)
    await add_file(client, "reports/requirements.txt", "alpha\n")
    await create(client)

    installing = await client.post(f"{REPORT}/runs")
    run_id = await triggered(session, RunCause.SCHEDULE)
    await orchestrator.claim(run_id)
    triggered_early = await orchestrator.spec(run_id)
    await built(EnvironmentStatus.FAILED)
    failed = await client.post(f"{REPORT}/runs")
    triggered_late = await orchestrator.spec(run_id)
    await built(EnvironmentStatus.READY)
    ready = await orchestrator.spec(run_id)

    not_yet = "The packages of version 1 are still being installed: run it once they are"
    never = (
        "The packages of version 1 could not be installed: its build log says why. Publish "
        "again to install them again"
    )
    assert (installing.status_code, installing.json()["detail"]) == (409, not_yet)
    assert (triggered_early.status_code, triggered_early.json()["detail"]) == (422, not_yet)
    assert (failed.status_code, failed.json()["detail"]) == (400, never)
    assert (triggered_late.status_code, triggered_late.json()["detail"]) == (422, never)
    assert ready.json()["environment"] is not None


async def test_run_waits_for_the_packages_of_a_transformation_too(
    client: httpx.AsyncClient,
) -> None:
    await add_file(client, "dbt/dbt_project.yml", "name: shop\n")
    code = CODE | {"folder": "dbt", "main": "dbt_project.yml"}
    moved = await client.patch(f"{PROJECT}/transformations/@mart", json={"code": code})
    assert moved.status_code == 200, moved.text
    nightly = {"display_name": "nightly", "target": {"kind": "transformation", "id": "@mart"}}
    await client.post(JOBS, json=nightly)

    refused = await client.post(f"{JOBS}/@nightly/runs")

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "Transformation 'mart' has no published version: publish its code first",
    )


async def test_a_disabled_account_runs_nothing(client: httpx.AsyncClient) -> None:
    job = await create(client)
    account = f"{PROJECT}/service-accounts/{job['script']['run_as']['id']}"
    await client.patch(account, json={"enabled": False})

    refused = await client.post(f"{REPORT}/runs")
    kept = await client.delete(account)

    assert refused.status_code == 409
    assert refused.json()["detail"].startswith(
        "Job 'report' runs as service account 'etl', which is disabled"
    )
    assert kept.status_code == 409
    assert "transformation 'mart', job 'report'" in kept.json()["detail"]


# --- Code from Git -----------------------------------------------------------------------


async def test_a_job_takes_its_file_from_git(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    code = {key: GIT[key] for key in ("kind", "url", "main")}

    job = await create(client, {"code": code}, parameters=[DAY])

    script = job["script"]
    assert script["code"] == GIT
    assert script["code_location"] == "https://git.example.com/jobs.git @ main: reports/daily.py"
    assert (script["has_code_secret"], script["published_version"]) == (False, None)
    assert (await client.get(JOBS)).json() == [job]
    assert await session.scalar(select(func.count()).select_from(TargetVersion)) == 0


@pytest.mark.parametrize(
    ("code", "problem"),
    [
        ({"main": "daily.sql"}, "The main file must be a Python file (.py) or a notebook"),
        ({"main": "../daily.py"}, "has an empty, '.' or '..' part"),
        ({"main": None}, "Input should be a valid string"),
        ({"url": "git@git.example.com:jobs.git"}, "String should match pattern"),
        ({"ref": "--upload-pack=x"}, "String should match pattern"),
        ({"folder": "reports"}, "Extra inputs are not permitted"),
    ],
)
async def test_code_from_git_is_checked(
    client: httpx.AsyncClient, code: dict[str, Any], problem: str
) -> None:
    created = await ask(client, {"code": GIT | code})
    await create(client, {"code": GIT})
    changed = await client.patch(REPORT, json={"script": {"code": GIT | code}})

    for refused in (created, changed):
        assert refused.status_code == 422
        assert problem in refused.json()["detail"][0]["msg"]


async def test_the_token_is_sealed_and_never_shown(
    client: httpx.AsyncClient, session: AsyncSession, secret_box: SecretBox
) -> None:
    created = await ask(client, {"code": GIT, "code_secret": TOKEN})
    row = (await session.scalars(select(Script))).one()
    answers = [
        created,
        await client.get(REPORT),
        await client.get(JOBS),
        await client.patch(REPORT, json={"script": {"code_secret": TOKEN}}),
        await client.post(f"{REPORT}/runs"),
        # What is refused does not repeat it.
        await ask(client, {"code": GIT, "code_secret": TOKEN, "catalog": "lab"}),
        await ask(client, {"code": GIT, "code_secret": TOKEN * 100}),
        await ask(client, {"code": CODE, "code_secret": TOKEN}, display_name="other"),
    ]

    assert [a.status_code for a in answers] == [201, 200, 200, 200, 202, 422, 422, 400]
    assert not [answer.text for answer in answers if TOKEN in answer.text]
    assert created.json()["script"]["has_code_secret"] is True
    assert row.sealed_code_secret is not None
    assert TOKEN.encode() not in row.sealed_code_secret
    assert secret_box.open(row.sealed_code_secret, row.id.bytes) == {"secret": TOKEN}
    assert answers[-1].json()["detail"] == "Code from a workspace takes no secret"


async def test_a_new_repository_drops_the_token(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    async def token_after(**script: Any) -> tuple[bool, str | None]:
        """Whether one is saved after this change, and the one the next run gets."""
        job = await change(client, script=script)
        return job["script"]["has_code_secret"], (await ran(client, orchestrator))["code"]["token"]

    await create(client, {"code": GIT, "code_secret": TOKEN})
    elsewhere = GIT | {"url": "https://evil.example.com/jobs.git"}

    assert await token_after(code=GIT | {"ref": "v2", "main": "a.ipynb"}) == (True, TOKEN)
    assert await token_after(run_as_id="@etl") == (True, TOKEN)
    assert await token_after(code=elsewhere) == (False, None)
    assert await token_after(code=GIT) == (False, None)
    assert await token_after(code=elsewhere, code_secret="new") == (True, "new")
    assert await token_after(code_secret="") == (False, None)


async def test_code_from_git_stays_in_git(client: httpx.AsyncClient) -> None:
    job = await create(client, {"code": GIT, "code_secret": TOKEN})

    refused = await client.patch(REPORT, json={"script": {"code": CODE}})

    assert (refused.status_code, refused.json()["detail"]) == (
        400,
        "Where the code of Job 'report' comes from is fixed: make another job to move from git to "
        "workspace",
    )
    assert (await client.get(REPORT)).json() == job


async def test_code_from_git_has_no_versions(client: httpx.AsyncClient) -> None:
    await create(client, {"code": GIT})

    refused = [
        await client.post(f"{REPORT}/versions"),
        await client.get(f"{REPORT}/versions"),
        await client.get(f"{REPORT}/versions/1"),
        await client.get(f"{REPORT}/changes"),
    ]

    for response in refused:
        assert (response.status_code, response.json()["detail"]) == (
            400,
            "The code of Job 'report' comes from Git: it is not published and has no versions, "
            "as each run takes the latest commit",
        )


@pytest.mark.parametrize("main", ["reports/daily.py", "reports/daily.ipynb"])
@pytest.mark.parametrize("token", [TOKEN, None])
async def test_the_spec_of_code_from_git_matches_the_python_runner_contract(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, main: str, token: str | None
) -> None:
    code = GIT | {"main": main, "username": "ci"}
    await create(client, DEFAULT | {"code": code, "code_secret": token}, parameters=[DAY])

    body = await orchestrator.claimed_spec((await start(client))["id"])

    spec = body["spec"]
    jsonschema.validate(spec, json.loads(SPEC_SCHEMA.read_text(encoding="utf-8")))
    # The internet only while the code is fetched, and no packages of a version.
    assert (body["runner"], body["internet"], body["environment"]) == ("python", "fetch", None)
    assert spec["code"] == {
        "kind": "git",
        "url": "https://git.example.com/jobs.git",
        "ref": "main",
        "username": "ci",
        "token": token,
    }
    assert (spec["main"], spec["parameters"]) == (main, [DAY])
    assert (spec["output_uri"] is not None) == main.endswith(".ipynb")


async def test_a_run_of_git_code_records_its_commit_and_file(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client, {"code": GIT})
    run = await start(client)
    await orchestrator.claimed_spec(run["id"])
    result = {"commit": "4f2a9c1", "nodes": []}
    await orchestrator.finish(run["id"], RunStatus.SUCCEEDED, result=result)

    read = (await client.get(f"{PROJECT}/runs/{run['id']}")).json()

    assert (read["result"], read["main_file"]) == (result, "reports/daily.py")
    assert (read["code_version"], read["commit"]) == (None, "4f2a9c1")


async def test_another_repository_branch_or_file_counts_for_the_next_run_that_starts(
    client: httpx.AsyncClient, session: AsyncSession, orchestrator: FakeOrchestrator
) -> None:
    await create(client, {"code": GIT})
    first = (await start(client))["id"]
    before = (await orchestrator.claimed_spec(first))["spec"]
    # As a trigger queues it.
    waiting = str(await triggered(session, RunCause.SCHEDULE))
    moved = {"url": "https://git.example.com/new.git", "ref": "v2"}

    await change(client, script={"code": GIT | moved | {"main": "weekly.ipynb"}})
    # Asked again, as an orchestrator that lost the answer does: the run keeps its file.
    again = (await orchestrator.spec(first)).json()["spec"]
    await orchestrator.finish(first, RunStatus.SUCCEEDED)
    after_change = await ran(client, orchestrator, waiting)

    assert (before["main"], again["main"]) == ("reports/daily.py",) * 2
    assert after_change["main"] == "weekly.ipynb"
    assert {key: after_change["code"][key] for key in moved} == moved
    runs = (await client.get(f"{REPORT}/runs")).json()
    assert [run["main_file"] for run in runs] == ["weekly.ipynb", "reports/daily.py"]


async def test_a_token_that_cannot_be_opened_fails_the_run(
    client: httpx.AsyncClient,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    secret_box: SecretBox,
) -> None:
    await create(client, {"code": GIT, "code_secret": TOKEN})
    of_another_row = secret_box.seal({"secret": TOKEN}, b"another row")
    await session.execute(update(Script).values(sealed_code_secret=of_another_row))
    await session.commit()
    session.expire_all()
    run_id = (await start(client))["id"]
    await orchestrator.claim(run_id)

    refused = await orchestrator.spec(run_id)

    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "The access token of job 'report' cannot be decrypted: enter it again",
    )


# --- Who may do what ---------------------------------------------------------------------


@pytest.mark.parametrize("who", ["member", "user", "owner"])
async def test_who_may_do_what(
    client: httpx.AsyncClient,
    app: FastAPI,
    session: AsyncSession,
    orchestrator: FakeOrchestrator,
    run_outputs: FakeRunOutputStorage,
    who: str,
) -> None:
    """A member without use permission on the script's account, one with it, and an owner."""
    job = await create(client, {"code": CODE | {"main": "daily.ipynb"}}, parameters=[DAY])
    ended = (await start(client))["id"]
    await orchestrator.claimed_spec(ended)
    await orchestrator.finish(ended, RunStatus.SUCCEEDED)
    run = await session.get_one(Run, UUID(ended))
    await run_outputs.put(run.target_id, run.id, b"{}")
    await save(client, "reports/daily.py", "import helpers as h\n")
    body = {"email": "mia@example.com", "role": "owner" if who == "owner" else "member"}
    mia_id = (await client.post(f"{PROJECT}/members", json=body)).json()["user_id"]
    if who == "user":
        users = f"{PROJECT}/service-accounts/{job['script']['run_as']['id']}/users"
        assert (await client.put(f"{users}/{mia_id}")).status_code == 204
    mia = (await session.scalars(select(User).filter_by(email="mia@example.com"))).one()
    app.dependency_overrides[get_principal] = lambda: principal_of(mia, ())
    uses, owns = who != "member", who == "owner"

    async def cancelled(run: httpx.Response) -> int:
        return (await client.post(f"{PROJECT}/runs/{run.json()['id']}/cancel")).status_code

    # See the job and its settings, run it as it is, cancel a run.
    seen = await client.get(REPORT)
    assert seen.json() == job | {"script": job["script"] | {"use_permission": uses}}
    assert (await client.get(JOBS)).json() == [seen.json()]
    for path in ("versions", "versions/1", "changes", "runs"):
        assert (await client.get(f"{REPORT}/{path}")).status_code == 200
    for values in (None, {"day": DAY["value"]}):
        as_set = await client.post(f"{REPORT}/runs", json={"parameters": values or {}})
        assert (as_set.status_code, await cancelled(as_set)) == (202, 200)

    # Run it with other values, publish, see logs, values and output.
    other = await client.post(f"{REPORT}/runs", json={"parameters": {"day": "2026-12-01"}})
    published = await client.post(f"{REPORT}/versions")
    details = (await client.get(f"{PROJECT}/runs/{ended}")).json()
    log = await client.get(f"{PROJECT}/runs/{ended}/logs")
    output = await client.get(f"{PROJECT}/runs/{ended}/output")
    assert (details["details_visible"], details["parameters"]) == (uses, [DAY] if uses else [])
    if uses:
        assert (other.status_code, await cancelled(other)) == (202, 200)
        assert (published.status_code, published.json()["number"]) == (201, 2)
        assert published.json()["published_by"]["email"] == "mia@example.com"
        assert (log.status_code, output.status_code) == (200, 200)
    else:
        assert [r.status_code for r in (other, published, log, output)] == [403] * 4
        only = "Only people who may use service account 'etl' can"
        assert other.json()["detail"] == f"{only} run Job 'report' with other values"
        assert published.json()["detail"] == f"{only} publish Job 'report'"

    # Make, change, enable, disable and delete it.
    asked = [
        await ask(client, display_name="mine"),
        await client.patch(REPORT, json={"script": {"code": CODE}}),
        await client.patch(REPORT, json={"parameters": [LIMIT]}),
        await client.patch(REPORT, json={"enabled": False}),
        await client.patch(REPORT, json={"enabled": True}),
        await client.delete(REPORT),
    ]
    statuses = [response.status_code for response in asked]
    assert statuses == ([201, 200, 200, 200, 200, 204] if owns else [403] * 6)


# --- Chains ------------------------------------------------------------------------------


async def test_jobs_start_after_a_script_and_never_in_a_loop(client: httpx.AsyncClient) -> None:
    report = await create(client)
    mart = {
        "display_name": "nightly",
        "target": {"kind": "transformation", "id": "@mart"},
        "triggers": after("script", "report"),
    }
    chained = await client.post(JOBS, json=mart)
    second = await create(client, display_name="summary", triggers=after("transformation", "mart"))

    loop = await client.patch(REPORT, json={"triggers": after("script", "summary")})
    itself = await client.patch(REPORT, json={"triggers": after("script", "report")})

    assert chained.status_code == 201, chained.text
    assert chained.json()["triggers"][0]["target"] == report["target"]
    assert second["triggers"][0]["target"]["display_name"] == "mart"
    assert (loop.status_code, loop.json()["detail"]) == (
        400,
        "These triggers would start one another in a loop: Job 'summary' → Job 'report' → "
        "Transformation 'mart' → Job 'summary'",
    )
    assert itself.status_code == 400
