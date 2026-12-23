"""Transformations whose code is in a workspace: publishing versions, and runs running
them. Who may publish is tested in test_access."""

import hashlib
import zipfile
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.environments import requirements
from control_plane.environments.models import Environment, EnvironmentStatus
from control_plane.environments.service import delete_unused as delete_unused_environments
from control_plane.runs.models import RunStatus
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.workspaces.blobs import delete_unused_blobs, git_hash
from control_plane.workspaces.models import Workspace, WorkspaceBlob
from tests.conftest import FakeOrchestrator, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
SHOP = f"{PROJECT}/transformations/@shop"
WORKSPACE_CODE = {
    "kind": "workspace",
    "workspace_id": "@Shared",
    "folder": "dbt/shop",
    "main": "dbt_project.yml",
}
DBT_PROJECT = "name: shop\nversion: '1.0'\nprofile: ternakdata\n"
MODEL = "select 1 as id\n"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await give(client, "etl", "write", "lab")


@pytest.fixture
async def team(client: httpx.AsyncClient) -> str:
    """The shared workspace, holding a dbt project in dbt/shop."""
    team = f"{PROJECT}/workspaces/@Shared"
    await write(client, team, "dbt/shop/dbt_project.yml", DBT_PROJECT)
    await write(client, team, "dbt/shop/models/a.sql", MODEL)
    await write(client, team, "dbt/other/models/b.sql", "select 2")
    return team


async def write(client: httpx.AsyncClient, team: str, path: str, content: str) -> None:
    """Creates the file, or saves it over the one there."""
    found = await client.get(f"{team}/files", params={"path": path})
    if found.status_code == 404:
        response = await client.post(f"{team}/files", json={"path": path, "content": content})
    else:
        response = await client.put(
            f"{team}/files",
            params={"path": path},
            json={"content": content, "revision": found.json()["revision"]},
        )
    assert response.status_code in (200, 201), response.text


async def create(client: httpx.AsyncClient, **change: Any) -> httpx.Response:
    return await client.post(
        f"{PROJECT}/transformations",
        json={
            "display_name": "shop",
            "kind": "dbt",
            "code": WORKSPACE_CODE,
            "catalog": "lab",
            "namespace": "analytics",
            "run_as_id": "@etl",
        }
        | change,
    )


async def publish(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(f"{SHOP}/versions")
    assert response.status_code == 201, response.text
    return response.json()


async def queue(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.post(f"{SHOP}/runs")
    assert response.status_code == 202, response.text
    return response.json()


# --- The code source --------------------------------------------------------------------


async def test_a_transformation_takes_code_from_a_workspace_folder(
    client: httpx.AsyncClient,
) -> None:
    created = await create(client)

    assert created.status_code == 201, created.text
    transformation = created.json()
    shared = (await client.get(f"{PROJECT}/workspaces/@Shared")).json()
    assert transformation["code"] == WORKSPACE_CODE | {"workspace_id": shared["id"]}
    assert transformation["code_location"] == "Shared/dbt/shop/dbt_project.yml"
    assert (transformation["published_version"], transformation["has_code_secret"]) == (None, False)


@pytest.mark.parametrize(
    "code",
    [
        WORKSPACE_CODE | {"folder": "../shop"},
        WORKSPACE_CODE | {"folder": "/dbt"},
        WORKSPACE_CODE | {"main": "models/"},
        WORKSPACE_CODE | {"main": "a/%2e%2e/b.yml"},
        {"kind": "workspace", "workspace_id": "0" * 12, "folder": "dbt/shop"},
        {"kind": "workspace", "folder": "dbt/shop", "main": "dbt_project.yml"},
    ],
)
async def test_invalid_workspace_code_is_rejected(client: httpx.AsyncClient, code: dict) -> None:
    assert (await create(client, code=code)).status_code == 422


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"code": WORKSPACE_CODE | {"main": "models/a.sql"}},
            "The main file of a dbt transformation is its project's dbt_project.yml",
        ),
        (
            {"settings": {"project_dir": "sub"}},
            "The main file of a dbt transformation is its project's sub/dbt_project.yml",
        ),
        ({"code_secret": "glpat-x"}, "Code from a workspace takes no secret"),
    ],
)
async def test_refused(client: httpx.AsyncClient, change: dict, message: str) -> None:
    response = await create(client, **change)

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_the_main_file_follows_the_dbt_project_folder(client: httpx.AsyncClient) -> None:
    created = await create(
        client,
        settings={"project_dir": "sub"},
        code=WORKSPACE_CODE | {"main": "sub/dbt_project.yml"},
    )
    assert created.status_code == 201, created.text

    moved = await client.patch(SHOP, json={"settings": {"project_dir": "other"}})

    assert moved.status_code == 400
    assert "other/dbt_project.yml" in moved.json()["detail"]


async def test_moving_code_to_a_workspace_drops_the_git_token(client: httpx.AsyncClient) -> None:
    await create(
        client,
        code={"kind": "git", "url": "https://git.example.com/a.git"},
        code_secret="glpat-x",
    )

    moved = await client.patch(SHOP, json={"code": WORKSPACE_CODE})

    assert moved.status_code == 200, moved.text
    assert moved.json()["has_code_secret"] is False


# --- Publishing -------------------------------------------------------------------------


async def test_publish_makes_a_version_of_the_folder(client: httpx.AsyncClient, team: str) -> None:
    await create(client)

    version = await publish(client)

    assert {k: version[k] for k in ("number", "folder", "main", "file_count", "size")} == {
        "number": 1,
        "folder": "dbt/shop",
        "main": "dbt_project.yml",
        "file_count": 2,
        "size": len(DBT_PROJECT) + len(MODEL),
    }
    assert (await client.get(SHOP)).json()["published_version"] == 1
    detail = (await client.get(f"{SHOP}/versions/1")).json()
    assert [(f["path"], f["hash"]) for f in detail["files"]] == [
        ("dbt_project.yml", git_hash(DBT_PROJECT.encode())),
        ("models/a.sql", git_hash(MODEL.encode())),
    ]
    assert (await client.get(f"{SHOP}/versions/2")).status_code == 404


async def test_nothing_changed_is_not_published_again(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    await publish(client)

    again = await client.post(f"{SHOP}/versions")

    assert (again.status_code, again.json()["detail"]) == (409, "Nothing changed since version 1")


async def test_changes_since_the_latest_version(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    before = (await client.get(f"{SHOP}/changes")).json()
    await publish(client)
    await write(client, team, "dbt/shop/models/a.sql", "select 3 as id")
    await write(client, team, "dbt/shop/models/c.sql", "select 4")
    deleted = await client.delete(f"{team}/files", params={"path": "dbt/shop/dbt_project.yml"})
    assert deleted.status_code == 204
    await write(client, team, "dbt/other/models/b.sql", "select 5")

    after = (await client.get(f"{SHOP}/changes")).json()

    assert before == {
        "version": None,
        "added": ["dbt_project.yml", "models/a.sql"],
        "changed": [],
        "removed": [],
        "location_changed": False,
        "environment_failed": False,
    }
    assert after == {
        "version": 1,
        "added": ["models/c.sql"],
        "changed": ["models/a.sql"],
        "removed": ["dbt_project.yml"],
        "location_changed": False,
        "environment_failed": False,
    }


async def test_a_new_folder_is_a_change(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    await publish(client)
    await write(client, team, "dbt/next/dbt_project.yml", DBT_PROJECT)
    await write(client, team, "dbt/next/models/a.sql", MODEL)
    await client.patch(SHOP, json={"code": WORKSPACE_CODE | {"folder": "dbt/next"}})

    changes = (await client.get(f"{SHOP}/changes")).json()
    version = await publish(client)

    assert (changes["added"], changes["changed"], changes["removed"]) == ([], [], [])
    assert changes["location_changed"] is True
    assert (version["number"], version["folder"]) == (2, "dbt/next")


async def test_a_folder_without_its_main_file_is_not_published(
    client: httpx.AsyncClient, team: str
) -> None:
    await create(client, code=WORKSPACE_CODE | {"folder": "dbt/other"})

    response = await client.post(f"{SHOP}/versions")

    assert response.status_code == 400
    assert response.json()["detail"] == (
        "The main file dbt_project.yml is not in folder dbt/other of workspace 'Shared'"
    )


async def reports(client: httpx.AsyncClient) -> str:
    """Shared workspace Reports, with the same dbt project at the same place."""
    added = await client.post(
        f"{PROJECT}/workspaces", json={"display_name": "Reports", "private": False}
    )
    assert added.status_code == 201, added.text
    workspace = f"{PROJECT}/workspaces/{added.json()['id']}"
    await write(client, workspace, "dbt/shop/dbt_project.yml", DBT_PROJECT)
    await write(client, workspace, "dbt/shop/models/a.sql", MODEL)
    return workspace


async def test_another_workspace_is_a_change(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    first = await publish(client)
    await reports(client)
    moved = await client.patch(SHOP, json={"code": WORKSPACE_CODE | {"workspace_id": "@Reports"}})

    changes = (await client.get(f"{SHOP}/changes")).json()
    second = await publish(client)

    assert moved.json()["code_location"] == "Reports/dbt/shop/dbt_project.yml"
    assert (changes["added"], changes["changed"], changes["removed"]) == ([], [], [])
    assert changes["location_changed"] is True
    assert (first["workspace_name"], second["workspace_name"]) == ("Shared", "Reports")
    assert second["workspace_id"] == moved.json()["code"]["workspace_id"]


async def test_renaming_the_workspace_is_no_change(client: httpx.AsyncClient) -> None:
    workspace = await reports(client)
    await create(client, code=WORKSPACE_CODE | {"workspace_id": "@Reports"})
    await publish(client)

    renamed = await client.patch(workspace, json={"display_name": "Monthly"})

    assert renamed.status_code == 200, renamed.text
    assert (await client.get(f"{SHOP}/changes")).json()["location_changed"] is False
    assert (await client.get(SHOP)).json()["code_location"].startswith("Monthly/")
    # A version is as it was published.
    assert (await client.get(f"{SHOP}/versions/1")).json()["workspace_name"] == "Reports"


async def test_code_comes_from_a_shared_workspace_of_the_project(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await client.post("/api/v1/projects", json={"display_name": "finance"})
    [elsewhere] = (await client.get("/api/v1/projects/@finance/workspaces")).json()
    private = await session.scalar(select(Workspace).where(Workspace.user_id.is_not(None)))
    assert private is not None

    # The same answer as for one that does not exist.
    for id_ in (elsewhere["id"], private.short_id, "0" * 12):
        code = WORKSPACE_CODE | {"workspace_id": id_}
        refused = await create(client, code=code)
        assert (refused.status_code, refused.json()["detail"]) == (
            400,
            f"Project 'sales' has no shared workspace '{id_}'",
        )
    await create(client)
    assert (await client.patch(SHOP, json={"code": code})).status_code == 400


async def test_a_workspace_with_the_code_of_a_target_stays(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    workspace = await reports(client)
    code = WORKSPACE_CODE | {"workspace_id": "@Reports"}
    await create(client, code=code)
    await create(client, code=code, display_name="shop too")

    refused = await client.delete(workspace)

    assert (refused.status_code, refused.json()["detail"]) == (
        409,
        "Workspace 'Reports' holds the code of Transformation 'shop', Transformation "
        "'shop too': give them code from elsewhere, or delete them, first",
    )
    # The database holds to it by itself.
    with pytest.raises(IntegrityError):
        async with session.begin_nested():
            await session.execute(delete(Workspace).where(Workspace.display_name == "Reports"))
    assert (await client.get(workspace)).status_code == 200


async def test_a_version_outlives_its_workspace(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    workspace = await reports(client)
    await create(client, code=WORKSPACE_CODE | {"workspace_id": "@Reports"})
    published = await publish(client)
    await client.patch(SHOP, json={"code": WORKSPACE_CODE})

    deleted = await client.delete(workspace)

    assert deleted.status_code == 204, deleted.text
    version = (await client.get(f"{SHOP}/versions/1")).json()
    assert published["workspace_id"] is not None
    assert (version["workspace_id"], version["workspace_name"]) == (None, "Reports")
    assert (await client.get(f"{SHOP}/changes")).json()["location_changed"] is True
    run = await queue(client)
    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]
    assert spec["code"]["files"] == {"dbt_project.yml": DBT_PROJECT, "models/a.sql": MODEL}


async def test_a_project_goes_with_workspaces_its_targets_used(
    client: httpx.AsyncClient, session: AsyncSession
) -> None:
    await reports(client)
    await create(client, code=WORKSPACE_CODE | {"workspace_id": "@Reports"})
    await publish(client)

    lab = await client.delete(f"{PROJECT}/catalogs/lab", params={"confirm_sql_name": "lab"})
    gone = await client.delete(PROJECT, params={"confirm_name": "sales"})

    assert (lab.status_code, gone.status_code) == (204, 204), (lab.text, gone.text)
    assert await session.scalar(select(func.count()).select_from(Workspace)) == 0


async def test_git_code_is_not_published(client: httpx.AsyncClient) -> None:
    await create(client, code={"kind": "git", "url": "https://git.example.com/a.git"})

    response = await client.post(f"{SHOP}/versions")

    assert response.status_code == 400
    assert "only code from a workspace is published" in response.json()["detail"]


async def test_versions_are_kept_latest_first(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    await publish(client)
    await write(client, team, "dbt/shop/models/a.sql", "select 3 as id")
    await publish(client)

    versions = (await client.get(f"{SHOP}/versions")).json()

    assert [v["number"] for v in versions] == [2, 1]
    assert (await client.get(SHOP)).json()["published_version"] == 2


# --- Runs -------------------------------------------------------------------------------


async def test_no_run_before_a_version_is_published(client: httpx.AsyncClient, team: str) -> None:
    await create(client)

    response = await client.post(f"{SHOP}/runs")

    assert (response.status_code, response.json()["detail"]) == (
        400,
        "Transformation 'shop' has no published version: publish its code first",
    )


async def test_the_spec_refuses_code_never_published(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    # A run queued while the code was in Git, as a job's schedule does.
    await create(client, code={"kind": "git", "url": "https://git.example.com/a.git"})
    run = await queue(client)
    await client.patch(SHOP, json={"code": WORKSPACE_CODE})

    await orchestrator.claim(run["id"])
    response = await orchestrator.spec(run["id"])

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "Transformation 'shop' has no published version: publish its code first"
    )


async def test_a_run_gets_the_published_files_never_the_live_ones(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await publish(client)
    await write(client, team, "dbt/shop/models/a.sql", "select 'edited' as id")
    await write(client, team, "dbt/shop/models/new.sql", "select 9")
    run = await queue(client)

    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]

    assert spec["code"] == {
        "kind": "workspace",
        "version": 1,
        "files": {"dbt_project.yml": DBT_PROJECT, "models/a.sql": MODEL},
    }
    assert spec["project_dir"] == ""
    assert (await client.get(f"{PROJECT}/runs/{run['id']}")).json()["code_version"] == 1


async def test_a_run_keeps_the_version_it_started_with(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await publish(client)
    first = await queue(client)
    await orchestrator.claimed_spec(first["id"])
    await write(client, team, "dbt/shop/models/a.sql", "select 3 as id")
    await publish(client)

    # Asked again, as an orchestrator that lost the answer does.
    again = await orchestrator.spec(first["id"])

    assert again.json()["spec"]["code"]["version"] == 1
    await orchestrator.finish(first["id"], RunStatus.SUCCEEDED)
    second = await queue(client)
    spec = (await orchestrator.claimed_spec(second["id"]))["spec"]
    assert (spec["code"]["version"], spec["code"]["files"]["models/a.sql"]) == (2, "select 3 as id")
    runs = (await client.get(f"{SHOP}/runs")).json()
    assert [r["code_version"] for r in runs] == [2, 1]


@pytest.mark.parametrize(("kind", "suffix"), [("python", "py"), ("notebook", "ipynb")])
async def test_another_main_file_runs_from_the_next_version_on(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, kind: str, suffix: str
) -> None:
    old, new = f"old.{suffix}", f"new.{suffix}"
    code = WORKSPACE_CODE | {"folder": "jobs"}
    team = f"{PROJECT}/workspaces/@Shared"
    created = await create(client, kind=kind, settings={"main": old}, code=code | {"main": old})
    assert created.status_code == 201, created.text
    await write(client, team, f"jobs/{old}", "")
    await publish(client)
    await client.delete(f"{team}/files", params={"path": f"jobs/{old}"})
    await write(client, team, f"jobs/{new}", "")
    changed = await client.patch(
        SHOP, json={"settings": {"main": new}, "code": code | {"main": new}}
    )
    assert changed.status_code == 200, changed.text

    async def ran() -> tuple[str, int, str]:
        """What the next run runs: its spec's main file, and the version and file it records."""
        run = await queue(client)
        assert run["main_file"] is None
        spec = (await orchestrator.claimed_spec(run["id"]))["spec"]
        assert spec["main"] in spec["code"]["files"]
        await orchestrator.finish(run["id"], RunStatus.FAILED)
        read = (await client.get(f"{PROJECT}/runs/{run['id']}")).json()
        return spec["main"], read["code_version"], read["main_file"]

    assert await ran() == (old, 1, old)
    await publish(client)
    assert await ran() == (new, 2, new)


async def test_a_dbt_run_records_no_main_file(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await publish(client)
    run = await queue(client)

    await orchestrator.claimed_spec(run["id"])

    assert (await client.get(f"{PROJECT}/runs/{run['id']}")).json()["main_file"] is None


# --- Blobs ------------------------------------------------------------------------------


async def test_a_version_keeps_its_blobs(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await create(client)
    await publish(client)
    deleted = await client.delete(f"{team}/folders", params={"path": "dbt/shop"})
    assert deleted.status_code == 200, deleted.text
    await session.execute(
        update(WorkspaceBlob).values(used_at=datetime.now(UTC) - timedelta(hours=2))
    )
    await session.commit()

    def open_db() -> nullcontext[AsyncSession]:
        return nullcontext(session)

    holders = [TargetVersionFile.hash]
    model = select(func.count()).where(WorkspaceBlob.hash == git_hash(MODEL.encode()))

    kept = await delete_unused_blobs(open_db, holders)
    still_there = await session.scalar(model)
    await client.delete(SHOP)
    gone = await delete_unused_blobs(open_db, holders)

    assert (kept, still_there, gone) == (0, 1, 2)


async def test_a_transformation_goes_with_its_versions_and_runs(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await publish(client)
    run = await queue(client)
    await orchestrator.claimed_spec(run["id"])
    await orchestrator.finish(run["id"], RunStatus.SUCCEEDED)

    deleted = await client.delete(SHOP)

    assert deleted.status_code == 204, deleted.text
    assert (await client.get(f"{PROJECT}/runs/{run['id']}")).status_code == 404


# --- Packages ---------------------------------------------------------------------------


def wheel(folder: Path, name: str, version: str, *requires: str) -> None:
    """A pure-Python wheel of package `name`."""
    info = f"{name}-{version}.dist-info"
    files = {
        f"{name}/__init__.py": f"VERSION = '{version}'\n",
        f"{info}/METADATA": f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n"
        + "".join(f"Requires-Dist: {requirement}\n" for requirement in requires),
        f"{info}/WHEEL": "Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\n"
        "Tag: py3-none-any\n",
    }
    files[f"{info}/RECORD"] = "".join(f"{path},,\n" for path in [*files, f"{info}/RECORD"])
    with zipfile.ZipFile(folder / f"{name}-{version}-py3-none-any.whl", "w") as archive:
        for path, content in files.items():
            archive.writestr(path, content)


@pytest.fixture(autouse=True)
def index(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A folder of packages in place of PyPI: alpha needs beta; gamma has only an sdist."""
    wheel(tmp_path, "alpha", "1.0", "beta>=2")
    wheel(tmp_path, "beta", "2.0")
    wheel(tmp_path, "beta", "2.1")
    (tmp_path / "gamma-1.0.tar.gz").write_bytes(b"")
    monkeypatch.setattr(requirements, "INDEX", ["--no-index", "--find-links", str(tmp_path)])


async def built(session: AsyncSession, status: EnvironmentStatus, **fields: Any) -> None:
    """Sets every environment's status, as an orchestrator does once it has built them."""
    await session.execute(update(Environment).values(status=status, **fields))
    await session.commit()


async def test_requirements_are_resolved_at_publish(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha  # needs beta\n")

    version = await publish(client)

    environment = version["environment"]
    detail = (await client.get(f"{SHOP}/versions/1")).json()["environment"]
    lockfile = detail["lockfile"]
    assert (environment["status"], environment["error"]) == ("queued", None)
    assert environment["hash"] == hashlib.sha256(lockfile.encode()).hexdigest()
    assert lockfile.startswith(f"# Python {requirements.PYTHON_VERSION} on ")
    assert "alpha==1.0 \\\n    --hash=sha256:" in lockfile
    assert "beta==2.1 \\\n    --hash=sha256:" in lockfile
    assert detail["log"] == ""


async def test_a_package_needing_an_sdist_is_refused(client: httpx.AsyncClient, team: str) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "gamma==1.0\n")

    response = await client.post(f"{SHOP}/versions")

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail.startswith("requirements.txt cannot be resolved with wheels:\n")
    assert "gamma==1.0 has no usable wheels" in detail
    assert (await client.get(f"{SHOP}/versions")).json() == []


async def test_a_requirement_that_is_not_plain_is_refused(
    client: httpx.AsyncClient, team: str
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n-r /proc/self/environ\n")

    response = await client.post(f"{SHOP}/versions")

    assert (response.status_code, response.json()["detail"]) == (
        400,
        "requirements.txt, line 2: options such as -r are not allowed: list packages only",
    )


async def test_requirements_without_a_package_need_no_environment(
    client: httpx.AsyncClient, team: str
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "# none yet\n")

    assert (await publish(client))["environment"] is None


async def test_the_same_lockfile_is_not_built_again(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n")
    first = await publish(client)
    await built(session, EnvironmentStatus.READY)
    await write(client, team, "dbt/shop/models/a.sql", "select 3 as id")

    second = await publish(client)

    assert second["environment"]["hash"] == first["environment"]["hash"]
    assert second["environment"]["status"] == "ready"
    assert await session.scalar(select(func.count()).select_from(Environment)) == 1


async def test_a_run_waits_for_its_packages(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n")
    await publish(client)

    building = await client.post(f"{SHOP}/runs")
    await built(session, EnvironmentStatus.FAILED, error="beta: 404")
    failed = await client.post(f"{SHOP}/runs")

    assert (building.status_code, building.json()["detail"]) == (
        409,
        "The packages of version 1 are still being installed: run it once they are",
    )
    assert (failed.status_code, failed.json()["detail"]) == (
        400,
        "The packages of version 1 could not be installed: its build log says why. Publish "
        "again to install them again",
    )


async def test_a_run_mounts_its_versions_environment(
    client: httpx.AsyncClient, team: str, session: AsyncSession, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n")
    environment = (await publish(client))["environment"]["hash"]
    await built(session, EnvironmentStatus.READY)

    run = await queue(client)
    # Built again meanwhile: its volume was found gone.
    await built(session, EnvironmentStatus.BUILDING)
    await orchestrator.claim(run["id"])
    waiting = await orchestrator.spec(run["id"])
    await built(session, EnvironmentStatus.READY)
    ready = await orchestrator.spec(run["id"])

    assert (waiting.status_code, waiting.json()["detail"]) == (
        422,
        "The packages of version 1 are still being installed: run it once they are",
    )
    assert ready.status_code == 200, ready.text
    assert ready.json()["environment"] == environment


async def test_a_run_without_packages_mounts_nothing(
    client: httpx.AsyncClient, team: str, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    await publish(client)
    run = await queue(client)

    assert (await orchestrator.claimed_spec(run["id"]))["environment"] is None


async def test_publishing_again_builds_a_failed_environment_again(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n")
    await publish(client)
    await built(session, EnvironmentStatus.FAILED, error="beta: 404", log="Resolved 2 packages\n")

    changes = (await client.get(f"{SHOP}/changes")).json()
    again = await publish(client)

    assert changes["environment_failed"] is True
    assert again["number"] == 2
    assert (again["environment"]["status"], again["environment"]["error"]) == ("queued", None)
    detail = (await client.get(f"{SHOP}/versions/2")).json()
    assert detail["environment"]["log"] == ""


async def test_unused_environments_are_deleted(
    client: httpx.AsyncClient, team: str, session: AsyncSession
) -> None:
    await create(client)
    await write(client, team, "dbt/shop/requirements.txt", "alpha\n")
    await publish(client)

    def open_db() -> nullcontext[AsyncSession]:
        return nullcontext(session)

    holders = [TargetVersion.environment_hash]
    kept = await delete_unused_environments(open_db, holders)
    await client.delete(SHOP)
    gone = await delete_unused_environments(open_db, holders)

    assert (kept, gone) == (0, 1)
