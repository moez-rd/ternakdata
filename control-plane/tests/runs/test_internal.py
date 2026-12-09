import importlib.util
import sys
from dataclasses import replace
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from fastapi import FastAPI

from control_plane.auth.oidc import OidcClient
from control_plane.deps import get_secret_box
from control_plane.sealing import SecretBox
from control_plane.settings import get_settings
from tests.conftest import RUN_ENVIRONMENT, FakeOrchestrator

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/sales"
RUNNERS_DIR = Path(__file__).resolve().parents[3] / "runners"


def _load_runner_spec(module_name: str, relative_path: str) -> ModuleType:
    if module_name in sys.modules:
        return sys.modules[module_name]
    path = RUNNERS_DIR / relative_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab, pipeline shop and transformation shop."""
    await client.post("/api/v1/projects", json={"slug": "sales", "display_name": "Sales"})
    await client.post(f"{PROJECT}/catalogs", json={"slug": "lab", "display_name": "Lab"})
    await client.post(
        f"{PROJECT}/connections",
        json={
            "slug": "shop",
            "display_name": "Shop",
            "kind": "postgres",
            "settings": {"host": "db", "database": "shop", "user": "reader"},
            "password": "s3cret",
        },
    )
    await client.post(
        f"{PROJECT}/pipelines",
        json={
            "slug": "shop",
            "display_name": "Shop",
            "connection": "shop",
            "catalog": "lab",
            "namespace": "shop_raw",
            "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
        },
    )
    await client.post(
        f"{PROJECT}/transformations",
        json={
            "slug": "shop",
            "display_name": "Shop",
            "repository_url": "https://git.example.com/analytics.git",
            "git_token": "glpat-s3cret",
            "catalog": "lab",
            "namespace": "analytics",
        },
    )


async def queue(client: httpx.AsyncClient, kind: str) -> str:
    response = await client.post(f"{PROJECT}/{kind}/shop/runs")
    assert response.status_code == 202, response.text
    return response.json()["id"]


def sign_in_as_control_plane(app: FastAPI, **change: Any) -> None:
    async def metadata() -> Any:
        return SimpleNamespace(token_endpoint="http://idp.test/token")

    oidc = SimpleNamespace(
        metadata=metadata, config=SimpleNamespace(client_id="cp", client_secret="cp-secret")
    )
    env = replace(RUN_ENVIRONMENT, oidc=cast(OidcClient, oidc), **change)
    app.state.runtime = replace(app.state.runtime, run_environment=env)


@pytest.mark.parametrize("token", [None, "wrong"])
async def test_only_the_orchestrator_gets_specs(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, token: str | None
) -> None:
    run_id = await queue(client, "pipelines")
    await orchestrator.claim(run_id)

    response = await orchestrator.spec(run_id, token=token)

    assert response.status_code == 401


async def test_no_specs_without_an_internal_token(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_id = await queue(client, "pipelines")
    await orchestrator.claim(run_id)
    monkeypatch.setattr(get_settings(), "internal_token", None)

    response = await orchestrator.spec(run_id)

    assert response.status_code == 503


async def test_spec_of_an_unknown_run(orchestrator: FakeOrchestrator) -> None:
    response = await orchestrator.spec("01a24e7c-ccb6-726a-8c70-53a29a384df0")

    assert response.status_code == 404


async def test_not_in_the_api_docs(client: httpx.AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]

    assert not [path for path in paths if path.startswith("/internal")]


@pytest.mark.parametrize(
    ("kind", "error"),
    [
        ("pipelines", "The secret of connection 'shop' cannot be decrypted: enter it again"),
        (
            "transformations",
            "The access token of transformation 'shop' cannot be decrypted: enter it again",
        ),
    ],
)
async def test_undecryptable_secrets_stop_the_run(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator, kind: str, error: str
) -> None:
    run_id = await queue(client, kind)
    await orchestrator.claim(run_id)
    other_key = SecretBox("another-test-key-that-is-long-enough")
    app.dependency_overrides[get_secret_box] = lambda: other_key

    response = await orchestrator.spec(run_id)

    assert response.status_code == 422
    assert response.json()["detail"] == error


@pytest.mark.parametrize(
    ("token_url_override", "token_url"),
    [(None, "http://idp.test/token"), ("http://idp:8080/token", "http://idp:8080/token")],
)
async def test_ingest_runner_signs_in_as_the_control_plane(
    client: httpx.AsyncClient,
    app: FastAPI,
    orchestrator: FakeOrchestrator,
    token_url_override: str | None,
    token_url: str,
) -> None:
    sign_in_as_control_plane(app, token_scope="lk", token_url=token_url_override)
    run_id = await queue(client, "pipelines")

    spec = (await orchestrator.claimed_spec(run_id))["spec"]

    assert spec["target"]["auth"] == {
        "token_url": token_url,
        "client_id": "cp",
        "client_secret": "cp-secret",
        "scope": "lk",
    }


@pytest.mark.parametrize(
    ("token_url_override", "token_url"),
    [(None, "http://idp.test/token"), ("http://idp:8080/token", "http://idp:8080/token")],
)
async def test_spark_signs_in_as_the_control_plane(
    client: httpx.AsyncClient,
    app: FastAPI,
    orchestrator: FakeOrchestrator,
    token_url_override: str | None,
    token_url: str,
) -> None:
    sign_in_as_control_plane(app, token_url=token_url_override)
    run_id = await queue(client, "transformations")

    spec = (await orchestrator.claimed_spec(run_id))["spec"]

    (catalog,) = spec["spark"]["catalogs"]
    assert catalog["auth"] == {
        "token_url": token_url,
        "client_id": "cp",
        "client_secret": "cp-secret",
        "scope": "openid",
    }


async def test_postgres_pipeline_spec_matches_ingest_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    ingest_spec = _load_runner_spec("_contract_ingest_spec", "ingest/src/ingest_runner/spec.py")
    sign_in_as_control_plane(app, token_url="http://keycloak:8080/token")
    queued = await client.post(
        f"{PROJECT}/pipelines/shop/runs",
        json={"tables": ["orders"], "full_refresh": True},
    )

    body = await orchestrator.claimed_spec(queued.json()["id"])
    parsed = ingest_spec.RunSpec.model_validate(body["spec"])

    assert body["runner"] == "ingest"
    assert (parsed.select, parsed.full_refresh) == (["orders"], True)
    assert parsed.source.kind == "postgres"


async def test_rest_api_pipeline_spec_matches_ingest_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    ingest_spec = _load_runner_spec("_contract_ingest_spec", "ingest/src/ingest_runner/spec.py")
    sign_in_as_control_plane(app, allow_private_sources=True)
    await client.post(
        f"{PROJECT}/connections",
        json={
            "slug": "shop-api",
            "display_name": "Shop API",
            "kind": "rest_api",
            "settings": {
                "base_url": "https://api.example.com/v1",
                "auth": {
                    "type": "oauth2_client_credentials",
                    "token_url": "https://auth.example.com/oauth/token",
                    "client_id": "shop-client",
                    "scope": "read:orders",
                },
                "headers": {"Accept": "application/json"},
            },
            "secret": "oauth-s3cret",
        },
    )
    await client.post(
        f"{PROJECT}/pipelines",
        json={
            "slug": "shop-api",
            "display_name": "Shop API",
            "connection": "shop-api",
            "catalog": "lab",
            "namespace": "shop_api_raw",
            "source": {
                "kind": "rest_api",
                "resources": [
                    {
                        "name": "orders",
                        "path": "orders",
                        "data_selector": "data",
                        "paginator": {"type": "json_link", "next_url_path": "next"},
                        "mode": "merge",
                        "primary_key": ["id"],
                        "cursor": {
                            "field": "updated_at",
                            "param": "updated_since",
                            "initial_value": "2026-01-01",
                        },
                    },
                    {
                        "name": "order_items",
                        "path": "orders/{orders.id}/items",
                        "paginator": {"type": "single_page"},
                        "mode": "merge",
                        "primary_key": ["_orders_id", "line_no"],
                    },
                ],
            },
        },
    )
    queued = await client.post(f"{PROJECT}/pipelines/shop-api/runs")

    body = await orchestrator.claimed_spec(queued.json()["id"])
    parsed = ingest_spec.RunSpec.model_validate(body["spec"])

    assert body["runner"] == "ingest"
    assert parsed.source.kind == "rest_api"
    assert parsed.source.allow_private is True
    assert parsed.names == ["orders", "order_items"]


async def test_transformation_spec_matches_dbt_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    dbt_spec = _load_runner_spec("_contract_dbt_spec", "dbt/src/dbt_runner/spec.py")
    sign_in_as_control_plane(app, token_url="http://keycloak:8080/token")
    await client.post(f"{PROJECT}/catalogs", json={"slug": "raw", "display_name": "Raw"})
    queued = await client.post(
        f"{PROJECT}/transformations/shop/runs",
        json={
            "command": "run",
            "select": ["+fct_daily_sales"],
            "exclude": ["tag:deprecated"],
            "full_refresh": True,
        },
    )

    body = await orchestrator.claimed_spec(queued.json()["id"])
    parsed = dbt_spec.RunSpec.model_validate(body["spec"])

    assert body["runner"] == "dbt"
    assert parsed.dbt_args() == [
        "run",
        "--select",
        "+fct_daily_sales",
        "--exclude",
        "tag:deprecated",
        "--full-refresh",
    ]
    assert [c.name for c in parsed.spark.catalogs] == ["lab", "raw"]
