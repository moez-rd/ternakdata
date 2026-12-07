import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.runs.models import RunStatus
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from tests.conftest import FakeCatalogServer, FakeOrchestrator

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


async def queue(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    """Queues a run of shop and returns it."""
    response = await client.post(f"{TRANSFORMATIONS}/shop/runs", json=body or None)
    assert response.status_code == 202, response.text
    return response.json()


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


async def test_delete_removes_its_runs(client: httpx.AsyncClient) -> None:
    await create(client)
    run = await queue(client)
    await client.post(f"{TRANSFORMATIONS}/shop/runs/{run['id']}/cancel")

    assert (await client.delete(f"{TRANSFORMATIONS}/shop")).status_code == 204
    await create(client)
    response = await client.get(f"{TRANSFORMATIONS}/shop/runs/{run['id']}")
    assert response.status_code == 404


# --- Runs -------------------------------------------------------------------------------


async def test_spec_of_a_claimed_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    transformation = await create(client, git_username="ci", git_token="glpat-s3cret")
    run = await queue(client)

    body = await orchestrator.claimed_spec(run["id"])

    assert run["parameters"] == {
        "command": "build",
        "select": [],
        "exclude": [],
        "full_refresh": False,
    }
    assert body["runner"] == "dbt"
    spec = body["spec"]
    assert spec["transformation"] == f"transformation_{uuid.UUID(transformation['id']).hex}"
    assert spec["git"] == {
        "url": "https://git.example.com/analytics.git",
        "ref": "main",
        "subdirectory": "dbt/shop",
        "username": "ci",
        "token": "glpat-s3cret",
    }
    assert (spec["command"], spec["select"], spec["exclude"], spec["full_refresh"]) == (
        "build",
        [],
        [],
        False,
    )
    spark = spec["spark"]
    assert spark["remote"] == "sc://spark.test:15002"
    assert (spark["default_catalog"], spark["default_namespace"]) == ("lab", "analytics")
    # Every active catalog of the project, so models can read from them.
    assert [c["name"] for c in spark["catalogs"]] == ["lab", "raw"]
    for catalog in spark["catalogs"]:
        assert catalog["uri"] == "http://lakekeeper.internal.test/catalog"
        assert catalog["warehouse"].endswith(f"/{catalog['name']}")
        assert catalog["auth"] is None


async def test_run_with_a_command_and_selection(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    asked = {
        "command": "run",
        "select": ["+fct_sales", "tag:nightly"],
        "exclude": ["path:models/staging"],
        "full_refresh": True,
    }

    run = await queue(client, **asked)
    spec = (await orchestrator.claimed_spec(run["id"]))["spec"]

    assert run["parameters"] == asked
    assert {key: spec[key] for key in asked} == asked


@pytest.mark.parametrize(
    "body",
    [
        {"command": "seed"},
        {"command": "test", "full_refresh": True},
        {"select": ["--vars"]},
        {"select": ["a b"]},
        {"threads": 4},
    ],
)
async def test_run_parameters_are_checked(client: httpx.AsyncClient, body: dict[str, Any]) -> None:
    await create(client)

    response = await client.post(f"{TRANSFORMATIONS}/shop/runs", json=body)

    assert response.status_code == 422


async def test_finished_run_keeps_its_nodes(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run = await queue(client)
    await orchestrator.claim(run["id"])
    nodes = [
        {
            "name": "fct_sales",
            "kind": "model",
            "status": "success",
            "seconds": 0.5,
            "message": None,
            "relation": "lab.shop_mart.fct_sales",
        },
        {
            "name": "unique_fct_sales_id",
            "kind": "test",
            "status": "error",
            "seconds": 0.2,
            "message": "Got 3 results",
            "relation": None,
        },
    ]
    await orchestrator.finish(
        run["id"],
        RunStatus.FAILED,
        commit_sha="abc",
        nodes=nodes,
        error="1 of 2 failed: unique_fct_sales_id (test)",
    )

    finished = (await client.get(f"{TRANSFORMATIONS}/shop/runs/{run['id']}")).json()

    assert (finished["status"], finished["commit_sha"], finished["nodes"]) == (
        "failed",
        "abc",
        nodes,
    )
    assert finished["error"] == "1 of 2 failed: unique_fct_sales_id (test)"


async def test_one_running_and_one_queued_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    first = await queue(client)
    waiting = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    await orchestrator.claim(first["id"])
    second = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    third = await client.post(f"{TRANSFORMATIONS}/shop/runs")
    deleted = await client.delete(f"{TRANSFORMATIONS}/shop")

    assert waiting.status_code == 409
    assert waiting.json()["detail"] == "Transformation 'shop' already has a run waiting"
    assert second.status_code == 202
    assert third.status_code == 409
    assert deleted.status_code == 409


async def test_cancel_and_logs(client: httpx.AsyncClient, orchestrator: FakeOrchestrator) -> None:
    await create(client)
    run = await queue(client)
    await orchestrator.claim(run["id"])
    await orchestrator.log(run["id"], "Running with dbt\n")

    cancelled = await client.post(f"{TRANSFORMATIONS}/shop/runs/{run['id']}/cancel")
    logs = await client.get(f"{TRANSFORMATIONS}/shop/runs/{run['id']}/logs")

    assert cancelled.json()["cancel_requested_at"] is not None
    assert [log["text"] for log in logs.json()] == ["Running with dbt\n"]


async def test_list_runs_newest_first(client: httpx.AsyncClient) -> None:
    await create(client)
    ids = []
    for _ in range(3):
        run = await queue(client)
        await client.post(f"{TRANSFORMATIONS}/shop/runs/{run['id']}/cancel")
        ids.append(run["id"])

    listed = (await client.get(f"{TRANSFORMATIONS}/shop/runs")).json()

    assert [r["id"] for r in listed] == ids[::-1]


async def test_runs_belong_to_their_transformation(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, slug="crm", display_name="CRM")
    run = await queue(client)

    assert (await client.get(f"{TRANSFORMATIONS}/crm/runs/{run['id']}")).status_code == 404
    pipeline_path = f"/api/v1/projects/sales/pipelines/shop/runs/{run['id']}"
    assert (await client.get(pipeline_path)).status_code == 404
