import asyncio
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.ports import RunOutcome
from control_plane.runs.launcher import RunLauncher
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from tests.conftest import FakeCatalogServer, FakeJobRunner

pytestmark = pytest.mark.anyio

TRANSFORMATIONS = "/api/v1/projects/sales/transformations"
SHOP = {
    "slug": "shop",
    "display_name": "Shop",
    "repository_url": "https://git.example.com/analytics.git",
    "subdirectory": "dbt/shop/",
    "catalog": "lab",
    "namespace": "analytics",
}


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs lab and raw (active) and broken (failed)."""
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})
    for slug in ("raw", "lab"):
        await client.post(
            "/api/v1/projects/sales/catalogs", json={"slug": slug, "display_name": slug}
        )
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/sales/catalogs", json={"slug": "broken", "display_name": "B"}
    )
    catalog_server.fail = False


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(TRANSFORMATIONS, json=SHOP | change)
    assert response.status_code == 201, response.text
    return response.json()


async def run(client: httpx.AsyncClient, launcher: RunLauncher) -> dict[str, Any]:
    """Starts a run of shop, waits for it to end, and returns it."""
    started = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    assert started.status_code == 202, started.text
    await launcher.wait()
    return (await client.get(f"{TRANSFORMATIONS}/shop/runs/{started.json()['id']}")).json()


# --- Transformations --------------------------------------------------------------------


async def test_create(client: httpx.AsyncClient) -> None:
    transformation = await create(client)

    assert {
        k: transformation[k]
        for k in ("slug", "ref", "subdirectory", "git_username", "has_git_token", "catalog")
    } == {
        "slug": "shop",
        "ref": "main",
        "subdirectory": "dbt/shop",
        "git_username": None,
        "has_git_token": False,
        "catalog": "lab",
    }


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, slug="crm", display_name="CRM")

    assert [t["slug"] for t in (await client.get(TRANSFORMATIONS)).json()] == ["crm", "shop"]
    assert (await client.get(f"{TRANSFORMATIONS}/shop")).json()["namespace"] == "analytics"
    assert (await client.get(f"{TRANSFORMATIONS}/nope")).status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"repository_url": "git@example.com:analytics.git"},
        {"repository_url": "ssh://git@example.com/analytics.git"},
        {"ref": "--upload-pack=touch /tmp/x"},
        {"subdirectory": "../outside"},
        {"subdirectory": "a\\b"},
        {"namespace": "shop-mart"},
        {"command": "run"},
    ],
)
async def test_invalid_fields_are_rejected(client: httpx.AsyncClient, change: dict) -> None:
    assert (await client.post(TRANSFORMATIONS, json=SHOP | change)).status_code == 422


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"catalog": "prod"}, "Project 'sales' has no catalog 'prod'"),
        ({"catalog": "broken"}, "Catalog 'broken' is not active"),
        (
            {"repository_url": "file:///srv/git/analytics"},
            "Local repositories (file://) are not allowed here: use an https:// URL",
        ),
    ],
)
async def test_refused(client: httpx.AsyncClient, change: dict, message: str) -> None:
    response = await client.post(TRANSFORMATIONS, json=SHOP | change)

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_duplicate_slug_is_a_conflict(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.post(TRANSFORMATIONS, json=SHOP)).status_code == 409


async def test_the_token_is_sealed_and_never_shown(
    client: httpx.AsyncClient, session: AsyncSession, secret_box: SecretBox
) -> None:
    created = await create(client, git_username="ci", git_token="glpat-s3cret")

    row = await session.get_one(Transformation, uuid.UUID(created["id"]))
    assert row.sealed_git_token is not None
    assert b"glpat-s3cret" not in row.sealed_git_token
    assert secret_box.open(row.sealed_git_token, row.id.bytes) == {"token": "glpat-s3cret"}
    assert created["has_git_token"] is True
    assert "glpat-s3cret" not in str(created)


async def test_update_keeps_or_removes_the_token(client: httpx.AsyncClient) -> None:
    await create(client, git_username="ci", git_token="glpat-s3cret")

    kept = await client.patch(f"{TRANSFORMATIONS}/shop", json={"ref": "v2", "namespace": "a2"})
    removed = await client.patch(
        f"{TRANSFORMATIONS}/shop", json={"git_token": "", "git_username": ""}
    )

    assert kept.status_code == 200
    assert (kept.json()["ref"], kept.json()["namespace"]) == ("v2", "a2")
    assert (kept.json()["has_git_token"], kept.json()["git_username"]) == (True, "ci")
    assert (removed.json()["has_git_token"], removed.json()["git_username"]) == (False, None)


async def test_a_new_repository_drops_the_old_token(client: httpx.AsyncClient) -> None:
    await create(client, git_token="glpat-s3cret")

    same = await client.patch(
        f"{TRANSFORMATIONS}/shop", json={"repository_url": SHOP["repository_url"]}
    )
    moved = await client.patch(
        f"{TRANSFORMATIONS}/shop", json={"repository_url": "https://evil.example.com/x.git"}
    )
    with_token = await client.patch(
        f"{TRANSFORMATIONS}/shop",
        json={"repository_url": "https://git.example.com/y.git", "git_token": "new"},
    )

    assert same.json()["has_git_token"] is True
    assert moved.json()["has_git_token"] is False
    assert with_token.json()["has_git_token"] is True


async def test_delete_removes_its_runs(
    client: httpx.AsyncClient, run_launcher: RunLauncher
) -> None:
    await create(client)
    finished = await run(client, run_launcher)

    assert (await client.delete(f"{TRANSFORMATIONS}/shop")).status_code == 204
    await create(client)
    response = await client.get(f"{TRANSFORMATIONS}/shop/runs/{finished['id']}")
    assert response.status_code == 404


# --- Runs -------------------------------------------------------------------------------


async def test_run_succeeds(
    client: httpx.AsyncClient, run_launcher: RunLauncher, dbt_runner: FakeJobRunner
) -> None:
    transformation = await create(client, git_username="ci", git_token="glpat-s3cret")

    finished = await run(client, run_launcher)

    assert finished["status"] == "succeeded"
    assert finished["commit_sha"] == "83050db07eba66455c25662857e895b3fa41a4fc"
    assert finished["tables"] is None
    assert [(n["name"], n["status"], n["relation"]) for n in finished["nodes"]] == [
        ("fct_sales", "success", "lab.shop_mart.fct_sales"),
        ("unique_fct_sales_id", "success", None),
    ]
    (spec,) = dbt_runner.specs
    assert spec["transformation"] == f"transformation_{uuid.UUID(transformation['id']).hex}"
    assert spec["git"] == {
        "url": "https://git.example.com/analytics.git",
        "ref": "main",
        "subdirectory": "dbt/shop",
        "username": "ci",
        "token": "glpat-s3cret",
    }
    assert spec["command"] == "build"
    spark = spec["spark"]
    assert spark["remote"] == "sc://spark.test:15002"
    assert (spark["default_catalog"], spark["default_namespace"]) == ("lab", "analytics")
    # Every active catalog of the project, so models can read from them.
    assert [c["name"] for c in spark["catalogs"]] == ["lab", "raw"]
    for catalog in spark["catalogs"]:
        assert catalog["uri"] == "http://lakekeeper.internal.test/catalog"
        assert catalog["warehouse"].endswith(f"/{catalog['name']}")
        assert catalog["auth"] is None


async def test_failed_run_keeps_its_nodes(
    client: httpx.AsyncClient, run_launcher: RunLauncher, dbt_runner: FakeJobRunner
) -> None:
    await create(client)
    dbt_runner.outcome = RunOutcome(
        status="failed",
        commit="abc",
        nodes=dbt_runner.outcome.nodes,
        error="1 of 2 failed: unique_fct_sales_id (test)",
    )

    finished = await run(client, run_launcher)

    assert (finished["status"], finished["commit_sha"], len(finished["nodes"])) == (
        "failed",
        "abc",
        2,
    )
    assert finished["error"] == "1 of 2 failed: unique_fct_sales_id (test)"


async def test_one_run_at_a_time(
    client: httpx.AsyncClient, run_launcher: RunLauncher, dbt_runner: FakeJobRunner
) -> None:
    await create(client)
    dbt_runner.gate = asyncio.Event()

    first = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    await dbt_runner.started.wait()
    second = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    deleted = await client.delete(f"{TRANSFORMATIONS}/shop")
    dbt_runner.gate.set()
    await run_launcher.wait()

    assert first.status_code == 202
    assert second.status_code == 409
    assert "already has a run in progress" in second.json()["detail"]
    assert deleted.status_code == 409
    assert (await run(client, run_launcher))["status"] == "succeeded"


async def test_list_runs_newest_first(client: httpx.AsyncClient, run_launcher: RunLauncher) -> None:
    await create(client)
    ids = [(await run(client, run_launcher))["id"] for _ in range(3)]

    listed = (await client.get(f"{TRANSFORMATIONS}/shop/runs")).json()

    assert [r["id"] for r in listed] == ids[::-1]


async def test_runs_belong_to_their_transformation(
    client: httpx.AsyncClient, run_launcher: RunLauncher
) -> None:
    await create(client)
    await create(client, slug="crm", display_name="CRM")
    finished = await run(client, run_launcher)

    assert (await client.get(f"{TRANSFORMATIONS}/crm/runs/{finished['id']}")).status_code == 404
    pipeline_path = f"/api/v1/projects/sales/pipelines/shop/runs/{finished['id']}"
    assert (await client.get(pipeline_path)).status_code == 404
