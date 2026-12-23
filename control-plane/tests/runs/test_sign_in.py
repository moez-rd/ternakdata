"""How a run gets its access: one token, of the service account it runs as, which reaches
what the grants give that account."""

import json
import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import CatalogObjectNotFoundError
from control_plane.users.models import User
from tests.conftest import (
    ISSUER_URL,
    AccessRefusedError,
    FakeCatalogServer,
    FakeObjectStorage,
    FakeOrchestrator,
    give,
    make_table,
)

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
JWT = re.compile(r"eyJ[\w-]+\.[\w-]+\.[\w-]+")
GIT = {"kind": "git", "url": "https://git.example.com/jobs.git"}
INGESTION = {"catalog": "lab", "namespace": "landing", "run_as_id": "@etl"}
# One target of every kind of run that writes where its target says: catalog lab. None names
# catalog other.
TARGETS: Mapping[str, dict[str, Any]] = {
    "dbt": {
        "kind": "dbt",
        "code": GIT,
        "catalog": "lab",
        "namespace": "analytics",
        "run_as_id": "@etl",
    },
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
# And one that says it in its code.
SCRIPT: dict[str, Any] = {"script": {"code": GIT | {"main": "a.py"}, "run_as_id": "@etl"}}


@pytest.fixture(autouse=True)
async def etl(client: httpx.AsyncClient, session: AsyncSession) -> ProjectSubject:
    """Project sales with catalogs lab, raw and other, a volume landing.files in lab and in
    raw, connections shop and files, and service account etl, which may write lab: whom its
    runs sign in as."""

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
    await give(client, "etl", "write", "lab")
    account = await session.scalar(select(User).where(User.name == "etl"))
    assert account is not None and account.project_id is not None
    return ProjectSubject(account.project_id, account.id, Access.WRITE, is_service_account=True)


async def claimed(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, kind: str = "dbt"
) -> str:
    """The id of a claimed run of a new target of `kind`."""
    targets = {"dbt": "transformations", "script": "jobs"}.get(kind, "ingestions")
    target = SCRIPT if kind == "script" else TARGETS[kind]
    created = await client.post(f"{PROJECT}/{targets}", json=target | {"display_name": "nightly"})
    assert created.status_code == 201, created.text
    return await run_again(client, orchestrator, targets)


async def run_again(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, targets: str = "transformations"
) -> str:
    queued = await client.post(f"{PROJECT}/{targets}/@nightly/runs", json={})
    assert queued.status_code == 202, queued.text
    await orchestrator.claim(queued.json()["id"])
    return queued.json()["id"]


@pytest.mark.parametrize("kind", [*TARGETS, "script"])
async def test_every_kind_of_run_gets_one_token_of_its_service_account(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    catalog_server: FakeCatalogServer,
    issuer: Issuer,
    etl: ProjectSubject,
    kind: str,
) -> None:
    await give(client, "etl", "read", "volume://raw/landing/files")
    run_id = await claimed(client, orchestrator, kind)
    before = dict(catalog_server.subject_access)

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
    # Starting a run gives its account nothing.
    assert catalog_server.subject_access == before


async def test_what_a_run_may_do_follows_the_grant_while_it_runs(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    catalog_server: FakeCatalogServer,
    etl: ProjectSubject,
) -> None:
    assert (await orchestrator.spec(await claimed(client, orchestrator))).status_code == 200
    lab, raw, _ = catalog_server.catalogs
    for catalog_id in (lab, raw):
        catalog_server.add_table(catalog_id, make_table(("landing",)))
    run = catalog_server.signed_in(etl)

    run.create_namespace(lab, ("marts",))
    run.create_table(lab, make_table(("marts",)))
    run.write(lab, ("landing",), "orders")
    # No grant on this one.
    with pytest.raises(CatalogObjectNotFoundError):
        run.read(raw, ("landing",), "orders")

    await give(client, "etl", "read", "lab")
    run.read(lab, ("landing",), "orders")
    with pytest.raises(AccessRefusedError):
        run.write(lab, ("landing",), "orders")
    with pytest.raises(AccessRefusedError):
        run.create_namespace(lab, ("more",))
    # Nor what it created itself.
    run.read(lab, ("marts",), "orders")
    with pytest.raises(AccessRefusedError):
        run.write(lab, ("marts",), "orders")
    await give(client, "etl", "write", "lab", "raw")
    run.write(lab, ("marts",), "orders")
    run.create_table(raw, make_table(("landing",), "copy"))

    grants = (await client.get(f"{PROJECT}/grants")).json()
    (grant,) = (
        g
        for g in grants
        if (g["receiver"]["kind"], g["object"]["catalog"]) == ("service_account", "lab")
    )
    assert (await client.delete(f"{PROJECT}/grants/{grant['id']}")).status_code == 204
    for namespace in ("landing", "marts"):
        with pytest.raises(CatalogObjectNotFoundError):
            run.read(lab, (namespace,), "orders")
    # Its other grants stay, also on what it created there.
    run.write(raw, ("landing",), "orders")
    run.write(raw, ("landing",), "copy")


@pytest.mark.parametrize("access", ["read", None])
@pytest.mark.parametrize("kind", TARGETS)
async def test_no_run_starts_without_write_access_to_its_namespace(
    client: httpx.AsyncClient,
    orchestrator: FakeOrchestrator,
    object_storage: FakeObjectStorage,
    kind: str,
    access: str | None,
) -> None:
    """Nor gets storage keys, which reach the namespace's files past the catalog server."""
    namespace = TARGETS[kind]["namespace"]
    if access:
        await give(client, "etl", access, "lab")
    else:
        grants = (await client.get(f"{PROJECT}/grants")).json()
        (grant,) = (g for g in grants if g["receiver"]["kind"] == "service_account")
        await client.delete(f"{PROJECT}/grants/{grant['id']}")

    # What it reads is not the question here.
    await give(client, "etl", "read", "volume://raw/landing/files")
    refused = await orchestrator.spec(await claimed(client, orchestrator, kind))

    where = f"namespace 'lab.{namespace}'"
    if volume := TARGETS[kind].get("volume"):
        where = f"volume 'lab.{namespace}.{volume}'"
    assert (refused.status_code, refused.json()["detail"]) == (
        422,
        f"Service account 'etl' has no write access to {where}. An owner of the project can give "
        "it on the Access page",
    )
    assert object_storage.keys == []


async def test_a_run_of_a_disabled_account_gets_no_token_and_no_grant(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, catalog_server: FakeCatalogServer
) -> None:
    run_id = await claimed(client, orchestrator)
    accounts = f"{PROJECT}/service-accounts"
    (account,) = (await client.get(accounts)).json()
    disabled = await client.patch(f"{accounts}/{account['id']}", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text

    before = dict(catalog_server.subject_access)
    refused = await orchestrator.spec(run_id)

    assert refused.status_code == 422
    assert "service account 'etl', which is disabled" in refused.json()["detail"]
    # It keeps its grants, so that enabling it is all it needs.
    assert catalog_server.subject_access == before != {}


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
    await give(client, "loader", "write", "lab")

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
    catalog_server.subject_access.clear()
    catalog_server.add_table(lab, make_table(("landing",)))
    run.write(lab, ("marts",), "orders")
    run.read(lab, ("marts",), "latest")
    with pytest.raises(CatalogObjectNotFoundError):
        run.read(lab, ("landing",), "orders")
    # It goes with the object.
    run.drop(lab, ("marts",), "orders")
    assert (lab, ("marts",), "orders") not in catalog_server.owners
