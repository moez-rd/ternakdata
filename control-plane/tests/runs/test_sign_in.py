"""How a run gets its access: one token, of the service account it runs as, granted write
access to every active catalog of the project just before the token is issued."""

import json
import re
from collections.abc import Mapping
from dataclasses import replace
from typing import Any
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.grants import ProjectGrants
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import CatalogObjectNotFoundError
from control_plane.runs.models import RunStatus
from control_plane.runtime import Runtime
from control_plane.users.models import User
from tests.conftest import ISSUER_URL, FakeCatalogServer, FakeOrchestrator, make_table

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
GIT = {"kind": "git", "url": "https://git.example.com/jobs.git"}
TRANSFORMATION = {"code": GIT, "catalog": "lab", "namespace": "analytics", "run_as_id": "@etl"}
INGESTION = {"catalog": "lab", "namespace": "landing", "run_as_id": "@etl"}
# One target of every kind of run, by its path in the project. Each writes catalog lab; none
# names catalog other.
TARGETS: Mapping[str, dict[str, Any]] = {
    "dbt": TRANSFORMATION | {"kind": "dbt"},
    "python": TRANSFORMATION | {"kind": "python", "settings": {"main": "a.py"}},
    "notebook": TRANSFORMATION | {"kind": "notebook", "settings": {"main": "a.ipynb"}},
    "tables": INGESTION
    | {
        "connection_id": "@shop",
        "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
    },
    "from a volume": INGESTION
    | {
        "source": {
            "kind": "volume",
            "volume": "raw.landing.files",
            "tables": [{"name": "orders", "path": "orders", "glob": "*.csv", "format": "csv"}],
        },
    },
    "into a volume": INGESTION
    | {
        "connection_id": "@files",
        "volume": "files",
        "folder": "shop",
        "source": {
            "kind": "s3",
            "files": [{"name": "pdfs", "prefix": "invoices", "glob": "**/*.pdf"}],
        },
    },
}


@pytest.fixture(autouse=True)
async def etl(client: httpx.AsyncClient, session: AsyncSession) -> ProjectSubject:
    """Project sales with catalogs lab, raw and other, a volume landing.files in lab and in
    raw, connections shop and files, and service account etl: whom its runs sign in as."""

    async def add(path: str, **body: Any) -> None:
        created = await client.post(f"/api/v1/projects{path}", json=body)
        assert created.status_code == 201, created.text

    await add("", display_name="sales")
    await add("/@sales/service-accounts", name="etl")
    for name in ("lab", "raw", "other"):
        await add("/@sales/catalogs", display_name=name, sql_name=name)
    for name in ("lab", "raw"):
        await add(f"/@sales/catalogs/{name}/volumes", namespace="landing", name="files")
    postgres = {"host": "db", "database": "shop", "user": "reader"}
    s3 = {"bucket": "shop-files", "access_key_id": "reader"}
    for name, kind, settings in (("shop", "postgres", postgres), ("files", "s3", s3)):
        await add(
            "/@sales/connections", display_name=name, kind=kind, settings=settings, secret="s3cret"
        )
    account = await session.scalar(select(User).where(User.name == "etl"))
    assert account is not None and account.project_id is not None
    return ProjectSubject(account.project_id, account.id, Access.WRITE, is_service_account=True)


async def claimed(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, kind: str = "dbt"
) -> str:
    """The id of a claimed run of a new target of `kind`."""
    targets = "transformations" if "code" in TARGETS[kind] else "ingestions"
    created = await client.post(
        f"{PROJECT}/{targets}", json=TARGETS[kind] | {"display_name": "nightly"}
    )
    assert created.status_code == 201, created.text
    return await run_again(client, orchestrator, targets)


async def run_again(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, targets: str = "transformations"
) -> str:
    queued = await client.post(f"{PROJECT}/{targets}/@nightly/runs", json={})
    assert queued.status_code == 202, queued.text
    await orchestrator.claim(queued.json()["id"])
    return queued.json()["id"]


@pytest.mark.parametrize("kind", TARGETS)
async def test_every_kind_of_run_gets_one_token_of_its_service_account(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    catalog_server: FakeCatalogServer,
    issuer: Issuer,
    etl: ProjectSubject,
    kind: str,
) -> None:
    run_id = await claimed(client, orchestrator, kind)
    assert catalog_server.subject_grants == []

    answer = await orchestrator.spec(run_id)

    assert answer.status_code == 200, answer.text
    spec = answer.json()["spec"]
    assert spec["auth"]["exchange_url"] == f"{ISSUER_URL}/oauth/token"
    claims = issuer.verify(spec["auth"]["token"], "lakekeeper")
    assert claims["sub"] == str(etl)
    assert claims["sub"].endswith(":write")
    assert claims["run_id"] == run_id
    assert claims["exp"] - claims["iat"] == 600
    # The only one: no other part of the spec has a token of its own.
    assert JWT.findall(json.dumps(spec)) == [spec["auth"]["token"]]
    # Every active catalog, also one the target does not name.
    assert sorted(catalog_server.subject_grants) == sorted(
        (catalog_id, etl) for catalog_id in catalog_server.catalogs
    )
    assert len(catalog_server.catalogs) == 3


async def test_later_runs_of_the_account_grant_only_new_catalogs(
    app: FastAPI,
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    runtime: Runtime,
    catalog_server: FakeCatalogServer,
) -> None:
    async def grants_of_a_run(run_id: str) -> int:
        before = len(catalog_server.subject_grants)
        assert (await orchestrator.spec(run_id)).status_code == 200
        await orchestrator.finish(run_id, RunStatus.SUCCEEDED)
        return len(catalog_server.subject_grants) - before

    assert await grants_of_a_run(await claimed(client, orchestrator)) == 3
    assert await grants_of_a_run(await run_again(client, orchestrator)) == 0

    await client.post(f"{PROJECT}/catalogs", json={"display_name": "dev", "sql_name": "dev"})
    assert await grants_of_a_run(await run_again(client, orchestrator)) == 1

    # After a restart, the catalog server is asked again.
    app.state.runtime = replace(runtime, grants=ProjectGrants(catalog_server))
    assert await grants_of_a_run(await run_again(client, orchestrator)) == 4


async def test_a_catalog_that_is_not_active_is_not_granted(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
) -> None:
    run_id = await claimed(client, orchestrator)
    other = await session.scalar(
        update(Catalog)
        .where(Catalog.sql_name == "other")
        .values(status=CatalogStatus.FAILED)
        .returning(Catalog.id)
    )

    assert (await orchestrator.spec(run_id)).status_code == 200

    granted = {catalog_id for catalog_id, _ in catalog_server.subject_grants}
    assert granted == set(catalog_server.catalogs) - {other}


@pytest.mark.parametrize("kind", ["dbt", "tables"])
async def test_no_run_gets_a_token_without_its_grant(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    catalog_server: FakeCatalogServer,
    kind: str,
) -> None:
    run_id = await claimed(client, orchestrator, kind)

    catalog_server.fail = True
    refused = await orchestrator.spec(run_id)
    catalog_server.fail = False

    assert (refused.status_code, refused.json()["detail"]) == (
        502,
        "Catalog server is unreachable",
    )
    assert (await orchestrator.spec(run_id)).status_code == 200


async def test_a_run_of_a_disabled_account_gets_no_token_and_no_grant(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, catalog_server: FakeCatalogServer
) -> None:
    run_id = await claimed(client, orchestrator)
    accounts = f"{PROJECT}/service-accounts"
    (account,) = (await client.get(accounts)).json()
    disabled = await client.patch(f"{accounts}/{account['id']}", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text

    refused = await orchestrator.spec(run_id)

    assert refused.status_code == 422
    assert "service account 'etl', which is disabled" in refused.json()["detail"]
    assert catalog_server.subject_grants == []


async def test_a_run_signs_in_as_the_account_it_started_as(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, issuer: Issuer, session: AsyncSession
) -> None:
    """Not the one its target had when the run was queued."""
    created = await client.post(
        f"{PROJECT}/transformations", json=TARGETS["dbt"] | {"display_name": "nightly"}
    )
    assert created.status_code == 201, created.text
    queued = await client.post(f"{PROJECT}/transformations/@nightly/runs", json={})
    await client.post(f"{PROJECT}/service-accounts", json={"name": "loader"})
    moved = await client.patch(f"{PROJECT}/transformations/@nightly", json={"run_as_id": "@loader"})
    assert moved.status_code == 200, moved.text

    spec = (await orchestrator.claimed_spec(queued.json()["id"]))["spec"]

    loader = await session.scalar(select(User.id).where(User.name == "loader"))
    _, _, kind, account_id, access = issuer.verify(spec["auth"]["token"], "lakekeeper")[
        "sub"
    ].split(":")
    assert (kind, UUID(account_id), access) == ("sa", loader, "write")


async def test_a_run_owns_what_it_creates(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    catalog_server: FakeCatalogServer,
    etl: ProjectSubject,
) -> None:
    assert (await orchestrator.spec(await claimed(client, orchestrator))).status_code == 200
    lab = next(iter(catalog_server.catalogs))
    run = catalog_server.signed_in(etl)

    run.create_namespace(lab, ("marts",))
    run.create_table(lab, make_table(("marts",)))
    run.create_view(lab, ("marts",), "latest")

    owned = {(lab, ("marts",), name) for name in (None, "orders", "latest")}
    assert {key for key, owner in catalog_server.owners.items() if owner == str(etl)} == owned
    # Ownership reaches it without any grant, and nothing else in the catalog.
    catalog_server.subject_grants.clear()
    catalog_server.add_table(lab, make_table(("landing",)))
    run.write(lab, ("marts",), "orders")
    run.read(lab, ("marts",), "latest")
    with pytest.raises(CatalogObjectNotFoundError):
        run.read(lab, ("landing",), "orders")
    # It goes with the object.
    run.drop(lab, ("marts",), "orders")
    assert (lab, ("marts",), "orders") not in catalog_server.owners
