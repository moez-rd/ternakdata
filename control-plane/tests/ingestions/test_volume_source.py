"""Ingestions that load files of a volume into tables: a volume source, with no connection."""

import json
import uuid
from typing import Any

import httpx
import pytest

from tests.conftest import RUN_ENVIRONMENT, FakeOrchestrator, give
from tests.ingestions.test_router import INGESTIONS, SHOP
from tests.runs.test_internal import _load_runner_spec

pytestmark = pytest.mark.anyio

RAW_VOLUMES = "/api/v1/projects/@sales/catalogs/raw/volumes"
SALES: dict[str, Any] = {
    "display_name": "sales",
    "catalog": "lab",
    "namespace": "sales_raw",
    "run_as_id": "@etl",
    "source": {
        "kind": "volume",
        "volume": "raw.landing.uploads",
        "tables": [{"name": "orders", "path": "orders", "glob": "**/*.csv", "format": "csv"}],
    },
}


@pytest.fixture(autouse=True)
async def uploads(client: httpx.AsyncClient) -> None:
    """Project sales with catalogs lab and raw, volume raw.landing.uploads, and connection
    shop to a database."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    for name in ("lab", "raw"):
        await client.post(
            "/api/v1/projects/@sales/catalogs", json={"display_name": name, "sql_name": name}
        )
    await give(client, "etl", "write", "lab", "raw")
    await client.post(
        "/api/v1/projects/@sales/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )
    volume = await client.post(RAW_VOLUMES, json={"namespace": "landing", "name": "uploads"})
    assert volume.status_code == 201, volume.text


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(INGESTIONS, json=SALES | change)
    assert response.status_code == 201, response.text
    return response.json()


async def test_files_of_a_volume_load_into_tables_with_no_connection(
    client: httpx.AsyncClient,
) -> None:
    ingestion = await create(client)

    assert ingestion["connection"] is None
    assert ingestion["source"]["volume"] == "raw.landing.uploads"
    assert ingestion["source"]["tables"] == [
        {
            "name": "orders",
            "path": "orders",
            "glob": "**/*.csv",
            "format": "csv",
            "mode": "append",
            "primary_key": [],
        }
    ]
    assert (ingestion["tables"], ingestion["volume"]) == (["orders"], None)
    listed = (await client.get(INGESTIONS)).json()
    assert [i["connection"] for i in listed] == [None]


async def test_the_source_names_the_volume_as_it_is_now(client: httpx.AsyncClient) -> None:
    await create(client)

    renamed = await client.patch(f"{RAW_VOLUMES}/landing/uploads", json={"name": "drops"})

    assert renamed.status_code == 200, renamed.text
    source = (await client.get(f"{INGESTIONS}/@sales")).json()["source"]
    assert source["volume"] == "raw.landing.drops"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"connection_id": "@shop"}, "A volume source reads no connection"),
        (
            {"source": SALES["source"] | {"volume": "raw.landing.nope"}},
            "Project 'sales' has no volume raw.landing.nope",
        ),
        ({"source": SALES["source"] | {"volume": "nope.landing.uploads"}}, "no catalog 'nope'"),
        ({"volume": "uploads"}, "Volume writes tables: an ingestion of it has no volume"),
        ({"source": SHOP["source"]}, "A postgres source needs a connection: name it"),
    ],
)
async def test_a_volume_source_is_checked(
    client: httpx.AsyncClient, change: dict[str, Any], message: str
) -> None:
    response = await client.post(INGESTIONS, json=SALES | change)

    assert response.status_code in (400, 404), response.text
    assert message in response.json()["detail"]


async def test_merge_needs_a_primary_key(client: httpx.AsyncClient) -> None:
    table = SALES["source"]["tables"][0] | {"mode": "merge"}

    response = await client.post(
        INGESTIONS, json=SALES | {"source": SALES["source"] | {"tables": [table]}}
    )

    assert response.status_code == 422
    assert "merge needs a primary_key" in response.text


async def test_a_source_of_another_kind_takes_or_drops_the_connection(
    client: httpx.AsyncClient,
) -> None:
    await create(client)

    keeps = await client.patch(f"{INGESTIONS}/@sales", json={"connection_id": "@shop"})
    to_shop = await client.patch(
        f"{INGESTIONS}/@sales", json={"connection_id": "@shop", "source": SHOP["source"]}
    )
    back = await client.patch(f"{INGESTIONS}/@sales", json={"source": SALES["source"]})

    assert keeps.status_code == 400
    assert "A volume source reads no connection" in keeps.json()["detail"]
    assert to_shop.status_code == 200, to_shop.text
    assert to_shop.json()["connection"]["display_name"] == "shop"
    assert to_shop.json()["source"]["kind"] == "postgres"
    assert back.status_code == 200, back.text
    assert (back.json()["connection"], back.json()["source"]["kind"]) == (None, "volume")


async def test_a_volume_an_ingestion_reads_stays(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.delete(
        f"{RAW_VOLUMES}/landing/uploads", params={"confirm_name": "uploads"}
    )

    assert response.status_code == 409
    assert "Ingestion 'sales' reads volume 'uploads'" in response.json()["detail"]


async def test_a_run_reads_the_volume_with_no_storage_key(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    volume = (await client.get(f"{RAW_VOLUMES}/landing/uploads")).json()
    queued = await client.post(f"{INGESTIONS}/@sales/runs", json={})

    body = await orchestrator.claimed_spec(queued.json()["id"])

    spec = body["spec"]
    read = spec["source_volume"]
    assert (spec["kind"], spec["settings"], spec["secret"]) == ("volume", {}, None)
    # The volume is source_volume, not part of the source.
    assert list(spec["source"]) == ["tables"]
    assert "storage" not in read
    assert read["prefix"] == f"volumes/{uuid.UUID(volume['id'])}/"
    assert read["path"] == "volume://raw/landing/uploads/"
    assert read["signer_uri"] == RUN_ENVIRONMENT.volume_signer_uri
    # The dlt runner takes it as it is.
    dlt_spec = _load_runner_spec("_contract_dlt_spec", "dlt/src/dlt_runner/spec.py")
    parsed = dlt_spec.parse_spec(json.dumps(spec))
    assert (parsed.kind, parsed.names) == ("volume", ["orders"])


async def test_clients_get_the_volume_source_schema(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/volume-source")

    assert response.status_code == 200
    body = response.json()
    assert (body["kind"], body["title"], body["source_items"]) == ("volume", "Volume", "tables")
    assert body["capabilities"] == ["merge"]
    assert "tables" in body["source_schema"]["properties"]


async def test_a_run_needs_read_on_the_volume(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    assert (await client.post(INGESTIONS, json=SALES)).status_code == 201
    for grant in (await client.get("/api/v1/projects/@sales/grants")).json():
        await client.delete(f"/api/v1/projects/@sales/grants/{grant['id']}")
    await give(client, "etl", "write", "lab.sales_raw")

    run_id = (await client.post(f"{INGESTIONS}/@sales/runs", json={})).json()["id"]
    await orchestrator.claim(run_id)

    refused = await orchestrator.spec(run_id)
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        "Service account 'etl' has no read access to volume 'raw.landing.uploads'. An owner of "
        "the project can give it on the Access page",
    )

    await give(client, "etl", "read", "volume://raw/landing/uploads")
    assert (await orchestrator.spec(run_id)).status_code == 200
