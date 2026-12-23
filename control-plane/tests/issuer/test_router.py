"""The issuer's endpoints: discovery and keys for Lakekeeper, and renewing run tokens
(RFC 8693 token exchange) as Iceberg clients do."""

import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from joserfc import jwt

from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.runs.models import RunStatus
from control_plane.runs.tokens import issue_query_token
from tests.conftest import ISSUER_URL, FakeOrchestrator, give

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
TOKEN_EXCHANGE = "urn:ietf:params:oauth:grant-type:token-exchange"
ACCESS_TOKEN = "urn:ietf:params:oauth:token-type:access_token"


@pytest.fixture(autouse=True)
async def sales(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab and ingestion shop."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(f"{PROJECT}/catalogs", json={"display_name": "lab", "sql_name": "lab"})
    await give(client, "etl", "write", "lab")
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


async def running_run(client: httpx.AsyncClient, orchestrator: FakeOrchestrator) -> tuple[str, str]:
    """A run the orchestrator claimed, and the run token its spec carries."""
    run_id = (await client.post(f"{PROJECT}/ingestions/@shop/runs")).json()["id"]
    spec = (await orchestrator.claimed_spec(run_id))["spec"]
    return run_id, spec["auth"]["token"]


def exchange_form(token: str, **extra: str) -> dict[str, str]:
    """The form Iceberg Java sends to renew a token."""
    return {
        "grant_type": TOKEN_EXCHANGE,
        "subject_token": token,
        "subject_token_type": ACCESS_TOKEN,
        "scope": "catalog",
        **extra,
    }


async def exchange(
    client: httpx.AsyncClient, form: dict[str, str], **kwargs: Any
) -> httpx.Response:
    return await client.post("/oauth/token", data=form, **kwargs)


async def test_discovery_names_the_issuer_and_its_keys(client: httpx.AsyncClient) -> None:
    document = (await client.get("/.well-known/openid-configuration")).json()

    assert document["issuer"] == ISSUER_URL
    assert document["jwks_uri"] == f"{ISSUER_URL}/.well-known/jwks.json"
    assert document["token_endpoint"] == f"{ISSUER_URL}/oauth/token"


async def test_jwks_has_the_key_tokens_are_signed_with(
    client: httpx.AsyncClient, issuer: Issuer
) -> None:
    token = issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=5)).value

    keys = (await client.get("/.well-known/jwks.json")).json()["keys"]

    header = jwt.decode(token, issuer.keys.key_set()).header
    assert header["kid"] in [key["kid"] for key in keys]
    assert header["alg"] == "RS256"
    assert all("d" not in key for key in keys)


async def test_tokens_carry_the_claims_lakekeeper_needs(issuer: Issuer) -> None:
    token = issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=5)).value

    claims = jwt.decode(token, issuer.keys.key_set()).claims

    assert claims["iss"] == ISSUER_URL
    assert claims["sub"] == "ternakdata"
    assert claims["aud"] == "lakekeeper"
    assert claims["exp"] - claims["iat"] == 300


async def test_a_running_run_renews_its_token(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    run_id, token = await running_run(client, orchestrator)

    response = await exchange(
        client,
        exchange_form(token, audience="lakekeeper", resource="http://lakekeeper:8181"),
        # Iceberg sends the current token as well; it is not needed.
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["issued_token_type"] == ACCESS_TOKEN
    assert body["token_type"] == "Bearer"
    assert 590 <= body["expires_in"] <= 600
    assert response.headers["cache-control"] == "no-store"
    old = issuer.verify(token, "lakekeeper")
    new = issuer.verify(body["access_token"], "lakekeeper")
    assert new["sub"] == old["sub"]
    assert new["run_id"] == old["run_id"] == run_id
    assert new["jti"] != old["jti"]
    # The renewed token renews as well.
    assert (await exchange(client, exchange_form(body["access_token"]))).status_code == 200


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED])
async def test_no_renewal_once_the_run_has_ended(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, status: RunStatus
) -> None:
    run_id, token = await running_run(client, orchestrator)
    await orchestrator.finish(run_id, status)

    response = await exchange(client, exchange_form(token))

    assert response.status_code == 400
    assert response.json() == {
        "error": "invalid_grant",
        "error_description": f"Run {run_id} is not running",
    }


async def test_no_renewal_once_the_run_is_cancelled(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    run_id, token = await running_run(client, orchestrator)
    assert (await client.post(f"{PROJECT}/runs/{run_id}/cancel")).status_code == 200

    response = await exchange(client, exchange_form(token))

    assert response.status_code == 400
    assert response.json()["error_description"] == f"Run {run_id} was cancelled"


async def test_no_renewal_while_the_runs_service_account_is_disabled(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    _, token = await running_run(client, orchestrator)
    accounts = f"{PROJECT}/service-accounts"
    (etl,) = (await client.get(accounts)).json()

    await client.patch(f"{accounts}/{etl['id']}", json={"enabled": False})
    refused = await exchange(client, exchange_form(token))
    await client.patch(f"{accounts}/{etl['id']}", json={"enabled": True})
    renewed = await exchange(client, exchange_form(token))

    assert refused.status_code == 400
    assert refused.json() == {
        "error": "invalid_grant",
        "error_description": "The token's service account is disabled",
    }
    assert renewed.status_code == 200, renewed.text


async def test_only_run_tokens_are_renewed(client: httpx.AsyncClient, issuer: Issuer) -> None:
    control_plane = issuer.issue("ternakdata", "lakekeeper", timedelta(minutes=5)).value

    response = await exchange(client, exchange_form(control_plane))

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_grant"


async def test_the_control_planes_own_subject_is_not_renewed_even_with_a_run_id(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    run_id, _ = await running_run(client, orchestrator)
    forged = issuer.issue(
        "ternakdata", "lakekeeper", timedelta(minutes=5), {"run_id": run_id}
    ).value

    response = await exchange(client, exchange_form(forged))

    assert response.status_code == 400
    assert response.json() == {
        "error": "invalid_grant",
        "error_description": "Only tokens of runs and query sessions are accepted",
    }


async def test_a_query_sessions_token_is_not_renewed(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    """It lasts as long as one query may, no longer."""
    await running_run(client, orchestrator)
    max_ = ProjectSubject(uuid.uuid7(), uuid.uuid7(), Access.READ)
    session = issue_query_token(issuer, max_, timedelta(minutes=5)).value

    response = await exchange(client, exchange_form(session))

    assert response.status_code == 400
    assert response.json() == {
        "error": "invalid_grant",
        "error_description": "Only run tokens are renewed",
    }


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(lambda token: token[:-4] + "AAAA", id="tampered"),
        pytest.param(lambda token: "not-a-jwt", id="garbage"),
    ],
)
async def test_invalid_tokens_are_refused(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, change: Any
) -> None:
    _, token = await running_run(client, orchestrator)

    response = await exchange(client, exchange_form(change(token)))

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_grant"


async def test_expired_tokens_are_refused(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer
) -> None:
    run_id, _ = await running_run(client, orchestrator)
    expired = jwt.encode(
        {"alg": "RS256", "kid": issuer.keys.signing_key()[0]},
        {
            "iss": ISSUER_URL,
            "sub": f"project:{uuid.uuid7()}:sa:{uuid.uuid7()}:write",
            "aud": "lakekeeper",
            "exp": 1,
            "run_id": run_id,
        },
        issuer.keys.signing_key()[1],
    )

    response = await exchange(client, exchange_form(expired))

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_grant"


@pytest.mark.parametrize(
    ("form", "error"),
    [
        ({"grant_type": "client_credentials"}, "unsupported_grant_type"),
        ({"subject_token": ""}, "invalid_request"),
        ({"subject_token_type": "urn:ietf:params:oauth:token-type:id_token"}, "invalid_request"),
        ({"requested_token_type": "urn:ietf:params:oauth:token-type:id_token"}, "invalid_request"),
        ({"audience": "someone-else"}, "invalid_target"),
    ],
)
async def test_malformed_requests_are_refused(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, form: dict[str, str], error: str
) -> None:
    _, token = await running_run(client, orchestrator)

    response = await exchange(client, exchange_form(token, **form))

    assert response.status_code == 400
    assert response.json()["error"] == error


async def test_json_is_refused(client: httpx.AsyncClient, orchestrator: FakeOrchestrator) -> None:
    _, token = await running_run(client, orchestrator)

    response = await client.post("/oauth/token", json=exchange_form(token))

    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


@pytest.mark.parametrize("grant_type", ["authorization_code", "refresh_token"])
async def test_mcp_grants_are_refused_without_an_idp(
    client: httpx.AsyncClient, grant_type: str
) -> None:
    response = await exchange(client, {"grant_type": grant_type})

    assert response.status_code == 400
    assert response.json() == {
        "error": "unsupported_grant_type",
        "error_description": f"Unsupported grant_type: {grant_type}",
    }
