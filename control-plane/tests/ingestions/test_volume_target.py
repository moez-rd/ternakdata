"""Ingestions of a connector that reads files: copied into a folder of a volume."""

import json
import uuid
from typing import Any

import httpx
import pytest

from control_plane.runs.models import RunStatus
from tests.conftest import RUN_ENVIRONMENT, FakeObjectStorage, FakeOrchestrator, give
from tests.ingestions.test_router import INGESTIONS, RUNS, SHOP
from tests.runs.test_internal import _load_runner_spec

pytestmark = pytest.mark.anyio

VOLUMES = "/api/v1/projects/@sales/catalogs/lab/volumes"
INVOICES = {
    "display_name": "invoices",
    "connection_id": "@files",
    "catalog": "lab",
    "namespace": "landing",
    "run_as_id": "@etl",
    "volume": "files",
    "folder": "shop",
    "source": {"kind": "s3", "files": [{"name": "pdfs", "prefix": "invoices", "glob": "**/*.pdf"}]},
}


@pytest.fixture(autouse=True)
async def files(client: httpx.AsyncClient) -> None:
    """Project sales with catalog lab, holding volume landing.files, and connections shop
    to a database and files to a bucket."""
    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects/@sales/service-accounts", json={"name": "etl"})
    await client.post(
        "/api/v1/projects/@sales/catalogs", json={"display_name": "lab", "sql_name": "lab"}
    )
    await give(client, "etl", "write", "lab")
    await client.post(
        "/api/v1/projects/@sales/connections",
        json={
            "display_name": "shop",
            "kind": "postgres",
            "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
            "secret": "s3cret",
        },
    )
    created = await client.post(
        "/api/v1/projects/@sales/connections",
        json={
            "display_name": "files",
            "kind": "s3",
            "settings": {"bucket": "shop-files", "access_key_id": "reader"},
            "secret": "s3cret",
        },
    )
    assert created.status_code == 201, created.text
    volume = await client.post(VOLUMES, json={"namespace": "landing", "name": "files"})
    assert volume.status_code == 201, volume.text


async def create(client: httpx.AsyncClient, **change: Any) -> dict[str, Any]:
    response = await client.post(INGESTIONS, json=INVOICES | change)
    assert response.status_code == 201, response.text
    return response.json()


async def test_files_are_copied_into_a_folder_of_a_volume(client: httpx.AsyncClient) -> None:
    ingestion = await create(client)

    assert ingestion["volume"] == "files"
    # Kept as a folder, as volumes name them.
    assert ingestion["folder"] == "shop/"
    assert ingestion["tables"] == ["pdfs"]
    assert (await client.get(f"{INGESTIONS}/@invoices")).json()["volume"] == "files"


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"volume": None}, "S3-compatible storage copies files: name the volume to copy into"),
        ({"volume": "nope"}, "Catalog 'lab' has no volume landing.nope"),
        ({"namespace": "shop_raw"}, "Catalog 'lab' has no volume shop_raw.files"),
        ({"folder": "a/../b"}, "folder: "),
    ],
)
async def test_files_need_a_volume_of_the_namespace(
    client: httpx.AsyncClient, change: dict[str, Any], message: str
) -> None:
    response = await client.post(INGESTIONS, json=INVOICES | change)

    assert response.status_code == 400, response.text
    assert response.json()["detail"].startswith(message)


async def test_tables_have_no_volume(client: httpx.AsyncClient) -> None:
    response = await client.post(INGESTIONS, json=SHOP | {"volume": "files"})

    assert response.status_code == 400, response.text
    assert "writes tables" in response.json()["detail"]


async def test_moving_the_copies_checks_the_new_place(client: httpx.AsyncClient) -> None:
    await create(client)
    await client.post(VOLUMES, json={"namespace": "archive", "name": "files"})

    moved = await client.patch(
        f"{INGESTIONS}/@invoices", json={"namespace": "archive", "folder": ""}
    )
    elsewhere = await client.patch(f"{INGESTIONS}/@invoices", json={"namespace": "landing_2"})

    assert moved.status_code == 200, moved.text
    assert (moved.json()["namespace"], moved.json()["folder"]) == ("archive", "")
    assert elsewhere.status_code == 400
    assert "no volume landing_2.files" in elsewhere.json()["detail"]


async def test_a_volume_an_ingestion_copies_into_stays(client: httpx.AsyncClient) -> None:
    await create(client)

    response = await client.delete(f"{VOLUMES}/landing/files", params={"confirm_name": "files"})

    assert response.status_code == 409
    assert "Ingestion 'invoices' copies into volume 'files'" in response.json()["detail"]
    assert (await client.delete(f"{INGESTIONS}/@invoices")).status_code == 204
    deleted = await client.delete(f"{VOLUMES}/landing/files", params={"confirm_name": "files"})
    assert deleted.status_code == 204


async def test_a_run_copies_through_the_volume_signer_with_no_storage_key(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, object_storage: FakeObjectStorage
) -> None:
    await create(client)
    volume = (await client.get(f"{VOLUMES}/landing/files")).json()
    queued = await client.post(f"{INGESTIONS}/@invoices/runs", json={"full_refresh": True})

    body = await orchestrator.claimed_spec(queued.json()["id"])

    target = body["spec"]["target"]
    assert (body["runner"], body["internet"]) == ("dlt", "run")
    assert object_storage.keys == []
    assert "storage" not in target
    assert target["kind"] == "volume"
    assert target["prefix"] == f"volumes/{uuid.UUID(volume['id'])}/shop/"
    assert target["path"] == "volume://lab/landing/files/shop/"
    assert target["signer_uri"] == RUN_ENVIRONMENT.volume_signer_uri
    # The dlt runner takes it as it is.
    dlt_spec = _load_runner_spec("_contract_dlt_spec", "dlt/src/dlt_runner/spec.py")
    parsed = dlt_spec.parse_spec(json.dumps(body["spec"]))
    assert (parsed.kind, parsed.names, parsed.full_refresh) == ("s3", ["pdfs"], True)


async def test_a_run_says_how_many_files_it_copied(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    await create(client)
    run = (await client.post(f"{INGESTIONS}/@invoices/runs")).json()
    await orchestrator.claim(run["id"])
    files = [{"name": "pdfs", "copied": 3, "skipped": 10, "failed": 1}]
    await orchestrator.finish(
        run["id"],
        RunStatus.FAILED,
        result={"files": files},
        error="1 of 14 files could not be copied. First: pdfs/a.pdf: ClientError: Access Denied",
    )

    finished = (await client.get(f"{RUNS}/{run['id']}")).json()

    assert finished["status"] == "failed"
    assert finished["result"] == {"files": files}


async def test_a_run_needs_write_on_its_volume_only(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator
) -> None:
    for grant in (await client.get("/api/v1/projects/@sales/grants")).json():
        await client.delete(f"/api/v1/projects/@sales/grants/{grant['id']}")
    await create(client)
    run = (await client.post(f"{INGESTIONS}/@invoices/runs")).json()
    await orchestrator.claim(run["id"])

    await give(client, "etl", "read", "volume://lab/landing/files")
    refused = await orchestrator.spec(run["id"])
    assert refused.status_code == 422
    assert "has no write access to volume 'lab.landing.files'" in refused.json()["detail"]

    await give(client, "etl", "write", "volume://lab/landing/files")
    assert (await orchestrator.spec(run["id"])).status_code == 200
