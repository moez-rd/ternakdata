"""Jobs that run a Python file or a notebook of their own. Who sees what of their runs is
tested in runs/test_details, and the check after their runs in grants/test_after_runs."""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import jsonschema
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.deps import get_principal
from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.environments import requirements
from control_plane.environments.models import Environment, EnvironmentStatus
from control_plane.jobs.models import Job
from control_plane.runs.models import Run, RunCause, RunStatus
from control_plane.targets.models import Target
from control_plane.users.admission import principal_of
from control_plane.users.models import User
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.workspaces.models import Workspace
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
DAY = {"name": "day", "type": "date", "value": "2026-12-19"}
LIMIT = {"name": "limit", "type": "integer", "value": 100}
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


# --- Changing it: the rest comes with TD-83 ----------------------------------------------


async def test_a_script_keeps_the_name_of_its_job(client: httpx.AsyncClient) -> None:
    await create(client, parameters=[DAY])

    renamed = await client.patch(REPORT, json={"display_name": "weekly", "retries": 1})

    assert renamed.status_code == 200, renamed.text
    job = renamed.json()
    assert (job["display_name"], job["target"]["display_name"]) == ("weekly", "weekly")
    assert (job["retries"], job["parameters"]) == (1, [DAY])


async def test_its_parameters_and_the_job_itself_stay(client: httpx.AsyncClient) -> None:
    job = await create(client, parameters=[DAY])

    changed = await client.patch(REPORT, json={"parameters": {}})
    deleted = await client.delete(REPORT)

    assert (changed.status_code, deleted.status_code) == (400, 400)
    assert (await client.get(REPORT)).json() == job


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
    ratio = {"name": "ratio", "type": "number", "value": 0.5}
    job = await create(client, parameters=[DAY, LIMIT, ratio])

    run = await start(client, day="2026-12-01", ratio=2)

    asked = [DAY | {"value": "2026-12-01"}, LIMIT, ratio | {"value": 2}]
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
    ],
)
async def test_other_names_and_types_are_refused(
    client: httpx.AsyncClient, values: dict[str, Any], problem: str
) -> None:
    await create(client, parameters=[DAY, LIMIT])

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


async def test_a_member_runs_it_as_it_is_and_with_use_permission_with_other_values(
    client: httpx.AsyncClient, app: FastAPI, session: AsyncSession
) -> None:
    job = await create(client, parameters=[DAY])
    added = await client.post(f"{PROJECT}/members", json={"email": "mia@example.com"})
    account = job["script"]["run_as"]["id"]
    mia = (await session.scalars(select(User).filter_by(email="mia@example.com"))).one()
    app.dependency_overrides[get_principal] = lambda: principal_of(mia, ())

    seen = (await client.get(REPORT)).json()
    as_set = await start(client)
    cancelled = await client.post(f"{PROJECT}/runs/{as_set['id']}/cancel")
    same = await client.post(f"{REPORT}/runs", json={"parameters": {"day": DAY["value"]}})
    await client.post(f"{PROJECT}/runs/{same.json()['id']}/cancel")
    other = await client.post(f"{REPORT}/runs", json={"parameters": {"day": "2026-12-01"}})
    making = await ask(client, display_name="mine")

    assert seen == job | {"script": job["script"] | {"use_permission": False}}
    assert (as_set["details_visible"], as_set["parameters"]) == (False, [])
    assert (cancelled.status_code, same.status_code) == (200, 202)
    assert (other.status_code, other.json()["detail"]) == (
        403,
        "Only people who may use service account 'etl' can run Job 'report' with other values",
    )
    assert making.status_code == 403

    app.dependency_overrides[get_principal] = lambda: LOCAL_PRINCIPAL
    users = f"{PROJECT}/service-accounts/{account}/users"
    given = await client.put(f"{users}/{added.json()['user_id']}")
    assert given.status_code == 204
    app.dependency_overrides[get_principal] = lambda: principal_of(mia, ())

    assert (await client.get(REPORT)).json()["script"]["use_permission"] is True
    assert (await start(client, day="2026-12-01"))["details_visible"] is True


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


# --- Chains ------------------------------------------------------------------------------


async def test_jobs_start_after_a_script_and_never_in_a_loop(client: httpx.AsyncClient) -> None:
    def after(kind: str, name: str) -> list[dict[str, Any]]:
        return [{"kind": "after", "target": {"kind": kind, "id": f"@{name}"}}]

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
