import importlib.util
import json
import sys
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import httpx
import jsonschema
import pytest
from fastapi import FastAPI

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.oidc import OidcClient
from control_plane.issuer.service import Issuer
from control_plane.sealing import SecretBox
from control_plane.settings import get_settings
from tests.conftest import ISSUER_URL, RUN_ENVIRONMENT, FakeObjectStorage, FakeOrchestrator
from tests.fake_idp import CONFIG

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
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
    """Project sales with catalog lab, ingestion shop and transformation shop."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )
    await client.post(
        f"{PROJECT}/ingestions",
        json={
            "display_name": "shop",
            "connection_id": "@shop",
            "catalog": "lab",
            "namespace": "shop_raw",
            "run_as_id": "@etl",
            "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
        },
    )
    await client.post(
        f"{PROJECT}/transformations",
        json={
            "display_name": "shop",
            "kind": "dbt",
            "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
            "code_secret": "glpat-s3cret",
            "catalog": "lab",
            "namespace": "analytics",
            "run_as_id": "@etl",
        },
    )


async def queue(client: httpx.AsyncClient, kind: str) -> str:
    response = await client.post(f"{PROJECT}/{kind}/@shop/runs")
    assert response.status_code == 202, response.text
    return response.json()["id"]


async def catalog_id(client: httpx.AsyncClient, name: str) -> str:
    return (await client.get(f"{PROJECT}/catalogs/{name}")).json()["id"]


def walk(value: Any) -> list[tuple[str, Any]]:
    """Every key and value in a JSON document, at any depth."""
    if isinstance(value, dict):
        pairs = list(value.items())
        return pairs + [pair for item in value.values() for pair in walk(item)]
    if isinstance(value, list):
        return [pair for item in value for pair in walk(item)]
    return []


@pytest.mark.parametrize("token", [None, "wrong"])
async def test_only_the_orchestrator_gets_specs(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, token: str | None
) -> None:
    run_id = await queue(client, "ingestions")
    await orchestrator.claim(run_id)

    response = await orchestrator.spec(run_id, token=token)

    assert response.status_code == 401


async def test_no_specs_without_an_internal_token(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    run_id = await queue(client, "ingestions")
    await orchestrator.claim(run_id)
    app.state.runtime = replace(app.state.runtime, internal_token=None)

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
        ("ingestions", "The secret of connection 'shop' cannot be decrypted: enter it again"),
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
    app.state.runtime = replace(app.state.runtime, secret_box=other_key)

    response = await orchestrator.spec(run_id)

    assert response.status_code == 422
    assert response.json()["detail"] == error


async def test_an_ingestion_run_writes_with_a_run_token(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    run_id = await queue(client, "ingestions")

    auth = (await orchestrator.claimed_spec(run_id))["spec"]["target"]["auth"]

    assert auth["exchange_url"] == f"{ISSUER_URL}/oauth/token"
    claims = issuer.verify(auth["token"], "lakekeeper")
    assert claims["sub"] == f"catalog:{await catalog_id(client, 'lab')}:writer"
    assert claims["run_id"] == run_id
    assert claims["exp"] - claims["iat"] == 600


async def test_an_ingestion_run_gets_storage_keys_for_its_namespace_only(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, object_storage: FakeObjectStorage
) -> None:
    run_id = await queue(client, "ingestions")

    storage = (await orchestrator.claimed_spec(run_id))["spec"]["target"]["storage"]

    [bucket] = object_storage.buckets
    assert object_storage.keys == [(bucket, "shop_raw", RUN_ENVIRONMENT.storage_key_lifetime)]
    assert storage == {
        "endpoint": RUN_ENVIRONMENT.storage_endpoint,
        "region": RUN_ENVIRONMENT.storage_region,
        "access_key": "temporary-1",
        "secret_key": "temporary-secret",
        "session_token": "temporary-session",
    }


async def test_no_run_gets_the_storage_root_key(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    settings = get_settings()

    for kind in ("ingestions", "transformations"):
        spec = (await orchestrator.claimed_spec(await queue(client, kind)))["spec"]
        assert settings.s3_secret_key.get_secret_value() not in json.dumps(spec)
        access_keys = {value for key, value in walk(spec) if key == "access_key"}
        assert settings.s3_access_key not in access_keys


async def test_a_run_does_not_start_without_storage_keys(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, object_storage: FakeObjectStorage
) -> None:
    run_id = await queue(client, "ingestions")
    await orchestrator.claim(run_id)
    object_storage.fail = True

    response = await orchestrator.spec(run_id)

    assert response.status_code == 502
    assert response.json()["detail"] == "Object storage is unreachable"


async def test_a_transformation_writes_its_catalog_and_reads_the_others(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "raw", "sql_name": "raw"})
    run_id = await queue(client, "transformations")

    catalogs = (await orchestrator.claimed_spec(run_id))["spec"]["spark"]["catalogs"]

    subjects = {c["name"]: issuer.verify(c["auth"]["token"], "lakekeeper")["sub"] for c in catalogs}
    assert subjects == {
        "lab": f"catalog:{await catalog_id(client, 'lab')}:writer",
        "raw": f"catalog:{await catalog_id(client, 'raw')}:reader",
    }
    assert {c["auth"]["exchange_url"] for c in catalogs} == {f"{ISSUER_URL}/oauth/token"}


@pytest.mark.parametrize("kind", ["ingestions", "transformations"])
async def test_no_idp_secret_leaves_the_control_plane(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator, kind: str
) -> None:
    run_id = await queue(client, kind)
    # Signing in through an IdP, whose client secret must stay here.
    oidc = OidcClient(CONFIG, httpx.AsyncClient())
    app.state.runtime = replace(
        app.state.runtime, authenticator=Authenticator(oidc, timedelta(hours=1))
    )

    spec = (await orchestrator.claimed_spec(run_id))["spec"]

    assert CONFIG.client_secret not in json.dumps(spec)
    assert not {"client_id", "client_secret", "credential"} & {key for key, _ in walk(spec)}


async def test_postgres_ingestion_spec_matches_dlt_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    ingest_spec = _load_runner_spec("_contract_dlt_spec", "dlt/src/dlt_runner/spec.py")
    queued = await client.post(
        f"{PROJECT}/ingestions/@shop/runs",
        json={"tables": ["orders"], "full_refresh": True},
    )

    body = await orchestrator.claimed_spec(queued.json()["id"])
    parsed = ingest_spec.parse_spec(json.dumps(body["spec"]))

    assert (body["runner"], body["internet"]) == ("dlt", "run")
    assert (parsed.select, parsed.full_refresh) == (["orders"], True)
    assert parsed.kind == "postgres"
    assert parsed.secret.get_secret_value() == "s3cret"


async def test_rest_api_ingestion_spec_matches_dlt_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    ingest_spec = _load_runner_spec("_contract_dlt_spec", "dlt/src/dlt_runner/spec.py")
    environment = replace(RUN_ENVIRONMENT, allow_private_sources=True)
    app.state.runtime = replace(app.state.runtime, run_environment=environment)
    await client.post(
        f"{PROJECT}/connections",
        json={
            "display_name": "shop-api",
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
        f"{PROJECT}/ingestions",
        json={
            "display_name": "shop-api",
            "connection_id": "@shop-api",
            "catalog": "lab",
            "namespace": "shop_api_raw",
            "run_as_id": "@etl",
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
    queued = await client.post(f"{PROJECT}/ingestions/@shop-api/runs")

    body = await orchestrator.claimed_spec(queued.json()["id"])
    parsed = ingest_spec.parse_spec(json.dumps(body["spec"]))

    assert (body["runner"], body["internet"]) == ("dlt", "run")
    assert parsed.kind == "rest_api"
    assert parsed.allow_private is True
    assert parsed.names == ["orders", "order_items"]


async def test_transformation_spec_matches_dbt_runner_contract(
    client: httpx.AsyncClient, app: FastAPI, orchestrator: FakeOrchestrator
) -> None:
    # The JSON Schema the dbt runner exports (dbt-runner --print-schema).
    schema = json.loads((RUNNERS_DIR / "dbt" / "spec.schema.json").read_text(encoding="utf-8"))
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "raw", "sql_name": "raw"})
    queued = await client.post(
        f"{PROJECT}/transformations/@shop/runs",
        json={
            "command": "run",
            "select": ["+fct_daily_sales"],
            "exclude": ["tag:deprecated"],
            "full_refresh": True,
        },
    )

    body = await orchestrator.claimed_spec(queued.json()["id"])
    spec = body["spec"]

    jsonschema.validate(spec, schema)
    assert (body["runner"], body["internet"]) == ("dbt", "fetch")
    assert (spec["command"], spec["select"], spec["exclude"], spec["full_refresh"]) == (
        "run",
        ["+fct_daily_sales"],
        ["tag:deprecated"],
        True,
    )
    assert spec["code"]["token"] == "glpat-s3cret"
    assert [c["name"] for c in spec["spark"]["catalogs"]] == ["lab", "raw"]


async def test_workspace_code_spec_matches_dbt_runner_contract(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    schema = json.loads((RUNNERS_DIR / "dbt" / "spec.schema.json").read_text(encoding="utf-8"))
    [shared] = (await client.get(f"{PROJECT}/workspaces")).json()
    for path in ("dbt/dbt_project.yml", "dbt/models/a.sql"):
        await client.post(
            f"{PROJECT}/workspaces/{shared['id']}/files", json={"path": path, "content": "x"}
        )
    code = {"kind": "workspace", "folder": "dbt", "main": "dbt_project.yml"}
    await client.patch(f"{PROJECT}/transformations/@shop", json={"code": code})
    await client.post(f"{PROJECT}/transformations/@shop/versions")
    queued = await client.post(f"{PROJECT}/transformations/@shop/runs")

    spec = (await orchestrator.claimed_spec(queued.json()["id"]))["spec"]

    jsonschema.validate(spec, schema)
    assert spec["code"] == {
        "kind": "workspace",
        "version": 1,
        "files": {"dbt_project.yml": "x", "models/a.sql": "x"},
    }


async def test_python_spec_matches_python_runner_contract(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    # The JSON Schema the Python runner exports (python-runner --print-schema).
    schema = json.loads((RUNNERS_DIR / "python" / "spec.schema.json").read_text(encoding="utf-8"))
    for name in ("raw", "mart", "other"):
        await client.post(f"{PROJECT}/catalogs", json={"display_name": name, "sql_name": name})
    await client.post(
        f"{PROJECT}/transformations",
        json={
            "display_name": "daily",
            "kind": "python",
            "settings": {
                "main": "jobs/daily.py",
                "reads": ["raw"],
                "writes": ["mart"],
                "parameters": [{"name": "day", "type": "date"}],
            },
            "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
            "catalog": "lab",
            "namespace": "analytics",
            "run_as_id": "@etl",
        },
    )
    queued = await client.post(
        f"{PROJECT}/transformations/@daily/runs", json={"parameters": {"day": "2026-12-19"}}
    )

    body = await orchestrator.claimed_spec(queued.json()["id"])
    spec = body["spec"]

    jsonschema.validate(spec, schema)
    assert (body["runner"], body["internet"]) == ("python", "fetch")
    assert spec["main"] == "jobs/daily.py"
    assert spec["parameters"] == [{"name": "day", "type": "date", "value": "2026-12-19"}]
    # Only the catalogs it names, and its own: never "other".
    subjects = {
        c["name"]: issuer.verify(c["auth"]["token"], "lakekeeper")["sub"]
        for c in spec["spark"]["catalogs"]
    }
    assert subjects == {
        "lab": f"catalog:{await catalog_id(client, 'lab')}:writer",
        "mart": f"catalog:{await catalog_id(client, 'mart')}:writer",
        "raw": f"catalog:{await catalog_id(client, 'raw')}:reader",
    }


async def test_notebook_spec_matches_python_runner_contract(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    schema = json.loads((RUNNERS_DIR / "python" / "spec.schema.json").read_text(encoding="utf-8"))
    await client.post(
        f"{PROJECT}/transformations",
        json={
            "display_name": "daily",
            "kind": "notebook",
            "settings": {"main": "jobs/daily.ipynb"},
            "code": {"kind": "git", "url": "https://git.example.com/jobs.git"},
            "catalog": "lab",
            "namespace": "analytics",
            "run_as_id": "@etl",
        },
    )
    queued = await client.post(f"{PROJECT}/transformations/@daily/runs", json={})

    body = await orchestrator.claimed_spec(queued.json()["id"])
    spec = body["spec"]

    jsonschema.validate(spec, schema)
    assert body["runner"] == "python"
    assert spec["main"] == "jobs/daily.ipynb"
    assert spec["output_uri"] == "http://control-plane.test/run-outputs/v1/output"
