from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.runs.models import RunStatus
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from tests.conftest import FakeCatalogServer, FakeOrchestrator

pytestmark = pytest.mark.anyio

TRANSFORMATIONS = "/api/v1/projects/@sales/transformations"
RUNS = "/api/v1/projects/@sales/runs"
GIT = {"kind": "git", "url": "https://git.example.com/analytics.git"}
SHOP = {
    "display_name": "shop",
    "kind": "dbt",
    "settings": {"project_dir": "dbt/shop/"},
    "code": GIT,
    "catalog": "lab",
    "namespace": "analytics",
    "run_as_id": "@etl",
}


def code(**change: Any) -> dict[str, Any]:
    return GIT | change


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient, catalog_server: FakeCatalogServer) -> None:
    """Project sales with catalogs lab and raw (active) and broken (failed)."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    for name in ("raw", "lab"):
        await client.post(
            "/api/v1/projects/@sales/catalogs", json={"display_name": name, "sql_name": name}
        )
    catalog_server.fail = True
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "broken", "sql_name": "broken"}
    )
    catalog_server.fail = False


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(TRANSFORMATIONS, json=SHOP | change)
    assert response.status_code == 201, response.text
    return response.json()


async def queue(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    """Queues a run of shop and returns it."""
    response = await client.post(f"{TRANSFORMATIONS}/@shop/runs", json=body or None)
    assert response.status_code == 202, response.text
    return response.json()


# --- Transformations --------------------------------------------------------------------


async def test_create(client: httpx.AsyncClient) -> None:
    transformation = await create(client)

    assert {
        k: transformation[k]
        for k in ("display_name", "kind", "settings", "code", "has_code_secret")
    } == {
        "display_name": "shop",
        "kind": "dbt",
        "settings": {"project_dir": "dbt/shop"},
        "code": GIT | {"ref": "main", "username": None},
        "has_code_secret": False,
    }
    assert transformation["catalog"] == "lab"


async def test_list_and_get(client: httpx.AsyncClient) -> None:
    await create(client)
    await create(client, display_name="crm")

    assert [t["display_name"] for t in (await client.get(TRANSFORMATIONS)).json()] == [
        "crm",
        "shop",
    ]
    assert (await client.get(f"{TRANSFORMATIONS}/@shop")).json()["namespace"] == "analytics"
    assert (await client.get(f"{TRANSFORMATIONS}/@nope")).status_code == 404


async def test_kinds_and_code_sources_are_listed(client: httpx.AsyncClient) -> None:
    kinds = (await client.get("/api/v1/transformation-kinds")).json()
    sources = (await client.get("/api/v1/code-sources")).json()

    assert [(k["kind"], k["title"]) for k in kinds] == [
        ("dbt", "dbt"),
        ("python", "Python"),
        ("notebook", "Notebook"),
    ]
    assert "project_dir" in kinds[0]["settings_schema"]["properties"]
    assert "select" in kinds[0]["run_request_schema"]["properties"]
    assert {"main", "reads", "writes", "parameters"} <= kinds[1]["settings_schema"][
        "properties"
    ].keys()
    assert [(c["kind"], (c["secret"] or {}).get("label"), c["published"]) for c in sources] == [
        ("git", "Access token", False),
        ("workspace", None, True),
    ]
    assert "url" in sources[0]["settings_schema"]["properties"]
    assert {"folder", "main"} <= sources[1]["settings_schema"]["properties"].keys()


@pytest.mark.parametrize(
    "change",
    [
        {"code": code(url="git@example.com:analytics.git")},
        {"code": code(url="ssh://git@example.com/analytics.git")},
        {"code": code(url="file:///srv/git/analytics")},
        {"code": code(ref="--upload-pack=touch /tmp/x")},
        {"code": code(kind="svn")},
        {"code": {"url": GIT["url"]}},
        {"kind": "sqlmesh"},
        {"settings": {"project_dir": "../outside"}},
        {"settings": {"project_dir": "a\\b"}},
        {"settings": {"threads": 4}},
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
    ],
)
async def test_refused(client: httpx.AsyncClient, change: dict, message: str) -> None:
    response = await client.post(TRANSFORMATIONS, json=SHOP | change)

    assert (response.status_code, response.json()["detail"]) == (400, message)


async def test_duplicate_name_is_a_conflict(client: httpx.AsyncClient) -> None:
    await create(client)

    assert (await client.post(TRANSFORMATIONS, json=SHOP)).status_code == 409


async def test_the_secret_is_sealed_and_never_shown(
    client: httpx.AsyncClient, session: AsyncSession, secret_box: SecretBox
) -> None:
    created = await create(client, code=code(username="ci"), code_secret="glpat-s3cret")

    row = (
        await session.scalars(
            select(Transformation).where(Transformation.short_id == created["id"])
        )
    ).one()
    assert row.sealed_code_secret is not None
    assert b"glpat-s3cret" not in row.sealed_code_secret
    assert secret_box.open(row.sealed_code_secret, row.id.bytes) == {"secret": "glpat-s3cret"}
    assert created["has_code_secret"] is True
    assert "glpat-s3cret" not in str(created)


async def test_update_keeps_or_removes_the_secret(client: httpx.AsyncClient) -> None:
    await create(client, code=code(username="ci"), code_secret="glpat-s3cret")

    kept = await client.patch(
        f"{TRANSFORMATIONS}/@shop",
        json={"code": code(ref="v2", username="ci"), "settings": {}, "namespace": "a2"},
    )
    removed = await client.patch(f"{TRANSFORMATIONS}/@shop", json={"code_secret": ""})

    assert kept.status_code == 200, kept.text
    body = kept.json()
    assert (body["code"]["ref"], body["settings"], body["namespace"]) == (
        "v2",
        {"project_dir": ""},
        "a2",
    )
    assert (body["has_code_secret"], body["code"]["username"]) == (True, "ci")
    assert removed.json()["has_code_secret"] is False


async def test_settings_are_checked_by_the_kind(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.patch(f"{TRANSFORMATIONS}/@shop", json={"settings": {"x": 1}})

    assert response.status_code == 400
    assert response.json()["detail"].startswith("Not valid dbt settings")


async def test_a_new_repository_drops_the_old_secret(client: httpx.AsyncClient) -> None:
    await create(client, code_secret="glpat-s3cret")

    same = await client.patch(f"{TRANSFORMATIONS}/@shop", json={"code": code(ref="dev")})
    moved = await client.patch(
        f"{TRANSFORMATIONS}/@shop", json={"code": code(url="https://evil.example.com/x.git")}
    )
    with_secret = await client.patch(
        f"{TRANSFORMATIONS}/@shop",
        json={"code": code(url="https://git.example.com/y.git"), "code_secret": "new"},
    )

    assert same.json()["has_code_secret"] is True
    assert moved.json()["has_code_secret"] is False
    assert with_secret.json()["has_code_secret"] is True


async def test_delete_removes_its_runs(client: httpx.AsyncClient) -> None:
    await create(client)
    run = await queue(client)
    await client.post(f"{RUNS}/{run['id']}/cancel")

    assert (await client.delete(f"{TRANSFORMATIONS}/@shop")).status_code == 204
    await create(client)
    response = await client.get(f"{RUNS}/{run['id']}")
    assert response.status_code == 404


# --- Runs -------------------------------------------------------------------------------


async def test_spec_of_a_claimed_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, session: AsyncSession
) -> None:
    transformation = await create(client, code=code(username="ci"), code_secret="glpat-s3cret")
    run = await queue(client)

    body = await orchestrator.claimed_spec(run["id"])

    assert run["parameters"] == {
        "command": "build",
        "select": [],
        "exclude": [],
        "full_refresh": False,
    }
    assert (body["runner"], body["internet"]) == ("dbt", "fetch")
    spec = body["spec"]
    # The runner names its state after the full UUID.
    full = await session.scalar(
        select(Transformation.id).where(Transformation.short_id == transformation["id"])
    )
    assert full is not None
    assert spec["transformation"] == f"transformation_{full.hex}"
    assert spec["code"] == {
        "kind": "git",
        "url": "https://git.example.com/analytics.git",
        "ref": "main",
        "username": "ci",
        "token": "glpat-s3cret",
    }
    assert spec["project_dir"] == "dbt/shop"
    assert (spec["command"], spec["select"], spec["exclude"], spec["full_refresh"]) == (
        "build",
        [],
        [],
        False,
    )
    spark = spec["spark"]
    assert (spark["default_catalog"], spark["default_namespace"]) == ("lab", "analytics")
    # Files of the catalogs' volumes, signed with the same run tokens.
    assert spark["volume_signer_uri"] == "http://control-plane.test/volume-signer"
    # Every active catalog of the project, so models can read from them.
    assert [c["name"] for c in spark["catalogs"]] == ["lab", "raw"]
    for catalog in spark["catalogs"]:
        assert catalog["uri"] == "http://lakekeeper.test/catalog"
        assert catalog["warehouse"].endswith(f"/{catalog['name']}")
        assert set(catalog["auth"]) == {"token", "exchange_url"}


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

    response = await client.post(f"{TRANSFORMATIONS}/@shop/runs", json=body)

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
        result={"commit": "abc", "nodes": nodes},
        error="1 of 2 failed: unique_fct_sales_id (test)",
    )

    finished = (await client.get(f"{RUNS}/{run['id']}")).json()

    assert (finished["status"], finished["result"]) == (
        "failed",
        {"commit": "abc", "nodes": nodes},
    )
    assert finished["error"] == "1 of 2 failed: unique_fct_sales_id (test)"


async def test_one_running_and_one_queued_run(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)

    first = await queue(client)
    waiting = await client.post(f"{TRANSFORMATIONS}/@shop/runs")
    await orchestrator.claim(first["id"])
    second = await client.post(f"{TRANSFORMATIONS}/@shop/runs")
    third = await client.post(f"{TRANSFORMATIONS}/@shop/runs")
    deleted = await client.delete(f"{TRANSFORMATIONS}/@shop")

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

    cancelled = await client.post(f"{RUNS}/{run['id']}/cancel")
    logs = await client.get(f"{RUNS}/{run['id']}/logs")

    assert cancelled.json()["cancel_requested_at"] is not None
    assert [log["text"] for log in logs.json()] == ["Running with dbt\n"]


async def test_list_runs_newest_first(client: httpx.AsyncClient) -> None:
    await create(client)
    ids = []
    for _ in range(3):
        run = await queue(client)
        await client.post(f"{RUNS}/{run['id']}/cancel")
        ids.append(run["id"])

    listed = (await client.get(f"{TRANSFORMATIONS}/@shop/runs")).json()

    assert [r["id"] for r in listed] == ids[::-1]


async def test_runs_report_their_transformation_target(client: httpx.AsyncClient) -> None:
    shop = await create(client)
    await create(client, display_name="crm")
    run = await queue(client)

    assert run["target"] == {
        "kind": "transformation",
        "id": shop["id"],
        "display_name": "shop",
    }
    assert (await client.get(f"{TRANSFORMATIONS}/@crm/runs")).json() == []
    assert (await client.get(RUNS, params={"kind": "ingestion", "target_id": "@shop"})).json() == []
