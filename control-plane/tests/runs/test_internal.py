from dataclasses import replace
from types import SimpleNamespace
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
    app.state.run_environment = replace(RUN_ENVIRONMENT, oidc=cast(OidcClient, oidc), **change)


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
