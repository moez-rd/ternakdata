"""The volume signer: signs the S3 requests of runs and query sessions, only within volumes
of the active catalogs their token's subject reaches, and only reads for a query session."""

import hashlib
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any
from urllib.parse import quote
from uuid import UUID, uuid4

import httpx
import pytest
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog as CatalogRow
from control_plane.catalogs.models import CatalogStatus
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import (
    CATALOG_SERVER_AUDIENCE,
    Access,
    ProjectSubject,
)
from control_plane.projects.models import Project
from control_plane.runs.models import RunStatus
from control_plane.runs.tokens import issue_query_token, issue_run_token
from control_plane.users.models import User
from tests.conftest import (
    RUN_ENVIRONMENT,
    S3_ACCESS_KEY,
    S3_SECRET_KEY,
    FakeCatalogServer,
    FakeOrchestrator,
    give,
)

pytestmark = pytest.mark.anyio

PROJECT = "/api/v1/projects/@sales"
SIGN = "/volume-signer/v1/aws/s3/sign"
LOCATE = "/volume-signer/v1/volumes"
S3 = RUN_ENVIRONMENT.storage_endpoint
UNSIGNED = {"x-amz-content-sha256": ["UNSIGNED-PAYLOAD"]}


@dataclass(frozen=True)
class Catalog:
    id: UUID
    bucket: str
    # The id of its volume `files.landing`.
    volume: UUID


@dataclass(frozen=True)
class Setup:
    run_id: str
    prod: Catalog
    lab: Catalog
    # Catalog prod of another project.
    finance: Catalog
    # Queries in project sales: a person's, who is a member of both projects, and the service
    # account etl's.
    person: ProjectSubject
    account: ProjectSubject
    # The path of etl in the API.
    etl: str


@pytest.fixture
async def setup(
    client: httpx.AsyncClient, orchestrator: FakeOrchestrator, session: AsyncSession
) -> Setup:
    """Catalogs prod and lab of project sales, and prod of project finance, each with a volume
    files.landing, and a running run of sales, as etl, which may write prod and lab."""

    async def add_catalog(project: str, name: str) -> Catalog:
        catalogs = f"{project}/catalogs"
        await client.post(catalogs, json={"display_name": name, "sql_name": name})
        volumes = f"{catalogs}/{name}/volumes"
        await client.post(volumes, json={"namespace": "files", "name": "landing"})
        catalog = (await client.get(f"{catalogs}/{name}")).json()
        volume = (await client.get(f"{volumes}/files/landing")).json()
        return Catalog(UUID(catalog["id"]), catalog["bucket"], UUID(volume["id"]))

    await client.post("/api/v1/projects", json={"display_name": "sales"})
    await client.post("/api/v1/projects", json={"display_name": "finance"})
    etl = await client.post(f"{PROJECT}/service-accounts", json={"name": "etl"})
    prod, lab = await add_catalog(PROJECT, "prod"), await add_catalog(PROJECT, "lab")
    finance = await add_catalog("/api/v1/projects/@finance", "prod")
    await give(client, "etl", "write", "prod", "lab")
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
            "catalog": "prod",
            "namespace": "shop_raw",
            "run_as_id": "@etl",
            "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
        },
    )
    run_id = (await client.post(f"{PROJECT}/ingestions/@shop/runs")).json()["id"]
    await orchestrator.claim(run_id)
    for project in (PROJECT, "/api/v1/projects/@finance"):
        member = await client.post(f"{project}/members", json={"email": "max@example.com"})
    account = await session.scalar(select(User).where(User.name == "etl"))
    assert account is not None and account.project_id is not None
    return Setup(
        run_id,
        prod,
        lab,
        finance,
        person=ProjectSubject(account.project_id, UUID(member.json()["user_id"]), Access.READ),
        account=ProjectSubject(
            account.project_id, account.id, Access.READ, is_service_account=True
        ),
        etl=f"{PROJECT}/service-accounts/{etl.json()['id']}",
    )


def run_token(issuer: Issuer, setup: Setup) -> str:
    subject = replace(setup.account, access=Access.WRITE)
    return issue_run_token(issuer, UUID(setup.run_id), subject, timedelta(minutes=5)).value


def query_token(issuer: Issuer, subject: ProjectSubject) -> str:
    return issue_query_token(issuer, subject, timedelta(minutes=5)).value


def url(catalog: Catalog, key: str = "", query: str = "", volume: UUID | None = None) -> str:
    """A path-style URL in the catalog's bucket; `key` is under its volume's folder."""
    path = f"volumes/{volume or catalog.volume}/{key}"
    return f"{S3}/{catalog.bucket}/{quote(path, safe='/~')}" + (f"?{query}" if query else "")


async def sign(
    client: httpx.AsyncClient,
    bearer: str | None,
    method: str,
    uri: str,
    headers: dict[str, list[str]] | None = None,
    body: str | None = None,
) -> httpx.Response:
    request: dict[str, Any] = {
        "region": "us-east-1",
        "uri": uri,
        "method": method,
        "headers": UNSIGNED if headers is None else headers,
        "properties": {},
    }
    if body is not None:
        request["body"] = body
    auth = {"Authorization": f"Bearer {bearer}"} if bearer is not None else {}
    return await client.post(SIGN, json=request, headers=auth)


def assert_signed(response: httpx.Response, method: str, uri: str) -> None:
    """Signed for `uri`, with a signature that plain SigV4 for S3 gives as well."""
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["uri"] == uri
    assert response.headers["cache-control"] == "no-store"
    headers = {name: values[0] for name, values in body["headers"].items()}
    authorization = headers.pop("Authorization")
    assert authorization.startswith(f"AWS4-HMAC-SHA256 Credential={S3_ACCESS_KEY}/")
    check = AWSRequest(method=method, url=uri, headers=headers)
    check.context["timestamp"] = headers["X-Amz-Date"]
    auth = S3SigV4Auth(Credentials(S3_ACCESS_KEY, S3_SECRET_KEY), "s3", "us-east-1")
    signature = auth.signature(auth.string_to_sign(check, auth.canonical_request(check)), check)
    assert authorization.endswith(f"Signature={signature}")


def refused(response: httpx.Response, status: int = 403) -> str:
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["code"] == status
    return error["message"]


# What a query session may have signed.


@pytest.mark.parametrize(
    ("method", "key", "query"),
    [
        ("GET", "2026/orders.csv", ""),
        ("HEAD", "2026/orders.csv", ""),
        ("GET", "2026/orders.csv", "partNumber=1"),
        ("GET", "a file with spaces.csv", "response-content-type=text%2Fplain"),
        ("GET", "", ""),
    ],
)
async def test_a_query_session_reads_files_of_a_volume(
    client: httpx.AsyncClient,
    issuer: Issuer,
    setup: Setup,
    method: str,
    key: str,
    query: str,
) -> None:
    uri = url(setup.prod, key, query)

    response = await sign(client, query_token(issuer, setup.person), method, uri)

    assert_signed(response, method, uri)


@pytest.mark.parametrize("suffix", ["", "2026/", "2026/ord"])
async def test_a_query_session_lists_a_volume(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, suffix: str
) -> None:
    prefix = quote(f"volumes/{setup.prod.volume}/{suffix}", safe="")
    uri = f"{S3}/{setup.prod.bucket}?delimiter=%2F&list-type=2&max-keys=100&prefix={prefix}"

    response = await sign(client, query_token(issuer, setup.person), "GET", uri)

    assert_signed(response, "GET", uri)


@pytest.mark.parametrize(
    ("method", "query"),
    [
        ("PUT", ""),
        ("DELETE", ""),
        ("POST", "uploads="),
        ("PUT", "partNumber=2&uploadId=abc"),
        ("POST", "uploadId=abc"),
        ("DELETE", "uploadId=abc"),
    ],
)
async def test_a_query_session_cannot_write(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, method: str, query: str
) -> None:
    uri = url(setup.prod, "2026/orders.csv", query)

    response = await sign(client, query_token(issuer, setup.person), method, uri)

    assert refused(response) == "The token may only read"


async def test_a_person_reads_the_volumes_of_catalogs_they_may_read(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    member = f"{PROJECT}/members/{setup.person.user_id}"
    person, uri = query_token(issuer, setup.person), url(setup.prod, "2026/orders.csv")
    locate = f"{LOCATE}/prod/files/landing"
    auth = {"Authorization": f"Bearer {person}"}
    (grant,) = (
        g
        for g in (await client.get(f"{PROJECT}/grants")).json()
        if (g["object"]["catalog"], g["receiver"]["kind"]) == ("prod", "all_people")
    )

    # All people read prod no more. The token is the one from before.
    assert (await client.delete(f"{PROJECT}/grants/{grant['id']}")).status_code == 204

    refused(await sign(client, person, "GET", uri))
    located = await client.get(locate, headers=auth)
    assert refused(located) == "The token reaches no volume 'prod.files.landing'"
    lab = url(setup.lab, "2026/orders.csv")
    assert_signed(await sign(client, person, "GET", lab), "GET", lab)
    # A service account with a grant, and the owners of the project, still do.
    for bearer in (query_token(issuer, setup.account), run_token(issuer, setup)):
        assert_signed(await sign(client, bearer, "GET", uri), "GET", uri)
    assert (await client.patch(member, json={"role": "owner"})).status_code == 200
    assert_signed(await sign(client, person, "GET", uri), "GET", uri)
    assert (await client.get(locate, headers=auth)).status_code == 200


async def test_a_service_account_reaches_the_volumes_its_grants_give(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    query, run = query_token(issuer, setup.account), run_token(issuer, setup)
    prod, lab = url(setup.prod, "2026/orders.csv"), url(setup.lab, "2026/orders.csv")

    # The tokens are the ones from before.
    await give(client, "etl", "read", "prod")
    for bearer in (query, run):
        assert_signed(await sign(client, bearer, "GET", prod), "GET", prod)
    assert refused(await sign(client, run, "PUT", prod)) == "The token may only read this volume"
    assert_signed(await sign(client, run, "PUT", lab), "PUT", lab)

    grants = (await client.get(f"{PROJECT}/grants")).json()
    (grant,) = (
        g
        for g in grants
        if (g["object"]["catalog"], g["receiver"]["kind"]) == ("prod", "service_account")
    )
    assert (await client.delete(f"{PROJECT}/grants/{grant['id']}")).status_code == 204
    for bearer in (query, run):
        refusal = refused(await sign(client, bearer, "GET", prod))
        assert refusal == f"The token reaches no volume {setup.prod.volume} in this bucket"
        located = await client.get(
            f"{LOCATE}/prod/files/landing", headers={"Authorization": f"Bearer {bearer}"}
        )
        assert refused(located) == "The token reaches no volume 'prod.files.landing'"


@pytest.mark.parametrize("access", ["read", "write"])
async def test_a_grant_on_a_namespace_reaches_its_volumes_only(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, access: str
) -> None:
    for grant in (await client.get(f"{PROJECT}/grants")).json():
        await client.delete(f"{PROJECT}/grants/{grant['id']}")
    volumes = f"{PROJECT}/catalogs/prod/volumes"
    other = await client.post(volumes, json={"namespace": "Private", "name": "salaries"})
    assert other.status_code == 201, other.text
    beside = url(setup.prod, "a.csv", volume=UUID(other.json()["id"]))
    # One on a table gives nothing else in its namespace.
    await give(client, "etl", access, "prod.files", "prod.private.salaries")
    token, file = run_token(issuer, setup), url(setup.prod, "a.csv")

    assert_signed(await sign(client, token, "GET", file), "GET", file)
    put = await sign(client, token, "PUT", file)
    if access == "write":
        assert_signed(put, "PUT", file)
    else:
        assert refused(put) == "The token may only read this volume"
    for method in ("GET", "PUT"):
        assert "reaches no volume" in refused(await sign(client, token, method, beside))
    auth = {"Authorization": f"Bearer {token}"}
    assert (await client.get(f"{LOCATE}/prod/files/landing", headers=auth)).status_code == 200
    located = await client.get(f"{LOCATE}/prod/Private/salaries", headers=auth)
    assert refused(located) == "The token reaches no volume 'prod.Private.salaries'"

    # Names are compared without case.
    await give(client, "etl", access, "prod.PRIVATE")
    assert_signed(await sign(client, token, "GET", beside), "GET", beside)


@pytest.mark.parametrize("access", ["read", "write"])
async def test_a_grant_on_a_volume_reaches_it_alone_until_it_is_taken_away(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, access: str
) -> None:
    for grant in (await client.get(f"{PROJECT}/grants")).json():
        await client.delete(f"{PROJECT}/grants/{grant['id']}")
    volumes = f"{PROJECT}/catalogs/prod/volumes"
    other = await client.post(volumes, json={"namespace": "files", "name": "other"})
    beside = url(setup.prod, "a.csv", volume=UUID(other.json()["id"]))
    file = url(setup.prod, "a.csv")
    run, query = run_token(issuer, setup), query_token(issuer, setup.account)
    await give(client, "etl", access, "volume://prod/files/landing")

    async def locate(token: str, name: str) -> httpx.Response:
        auth = {"Authorization": f"Bearer {token}"}
        return await client.get(f"{LOCATE}/prod/files/{name}", headers=auth)

    for token in (run, query):
        assert_signed(await sign(client, token, "GET", file), "GET", file)
        assert "reaches no volume" in refused(await sign(client, token, "GET", beside))
        assert (await locate(token, "landing")).status_code == 200
        # Whether there is a volume of that name is not told.
        for name in ("other", "nothing"):
            told = refused(await locate(token, name))
            assert told == f"The token reaches no volume 'prod.files.{name}'"
    put = await sign(client, run, "PUT", file)
    if access == "write":
        assert_signed(put, "PUT", file)
    else:
        assert refused(put) == "The token may only read this volume"
    assert refused(await sign(client, query, "PUT", file)) == "The token may only read"

    (grant,) = (await client.get(f"{PROJECT}/grants")).json()
    assert (await client.delete(f"{PROJECT}/grants/{grant['id']}")).status_code == 204
    # The tokens are the ones from before.
    for token in (run, query):
        assert "reaches no volume" in refused(await sign(client, token, "GET", file))
        assert "reaches no volume" in refused(await locate(token, "landing"))


async def test_every_token_reaches_the_catalogs_it_has_a_grant_on(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    run = run_token(issuer, setup)
    for bearer in (run, query_token(issuer, setup.person), query_token(issuer, setup.account)):
        for catalog in (setup.prod, setup.lab):
            file = url(catalog, "2026/orders.csv")
            prefix = quote(f"volumes/{catalog.volume}/2026/", safe="")
            listing = f"{S3}/{catalog.bucket}?delimiter=%2F&list-type=2&prefix={prefix}"

            assert_signed(await sign(client, bearer, "GET", file), "GET", file)
            assert_signed(await sign(client, bearer, "GET", listing), "GET", listing)
            write = await sign(client, bearer, "PUT", file)
            if bearer == run:
                assert_signed(write, "PUT", file)
            else:
                assert refused(write) == "The token may only read"


# What a run may have signed.


@pytest.mark.parametrize(
    ("method", "query"),
    [
        ("PUT", ""),
        ("DELETE", ""),
        ("POST", "uploads="),
        ("PUT", "partNumber=2&uploadId=abc"),
        ("GET", "uploadId=abc"),
        ("POST", "uploadId=abc"),
        ("DELETE", "uploadId=abc"),
        ("GET", ""),
    ],
)
async def test_a_run_writes_files_and_uploads_them_in_parts(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, method: str, query: str
) -> None:
    uri = url(setup.prod, "2026/orders.csv", query)

    response = await sign(client, run_token(issuer, setup), method, uri)

    assert_signed(response, method, uri)


async def test_the_body_hash_the_client_gives_is_the_one_signed(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    uri = url(setup.prod, "2026/orders.csv")
    digest = hashlib.sha256(b"id,amount\n").hexdigest()
    headers = {"x-amz-content-sha256": [digest], "Content-Type": ["text/csv"]}

    response = await sign(client, run_token(issuer, setup), "PUT", uri, headers)

    assert_signed(response, "PUT", uri)
    signed = response.json()["headers"]
    assert signed["X-Amz-Content-SHA256"] == [digest]
    assert signed["content-type"] == ["text/csv"]


async def test_a_copy_within_the_catalogs_volumes_is_signed(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    uri = url(setup.prod, "copy.csv")
    source = f"{setup.prod.bucket}/volumes/{setup.prod.volume}/2026/orders.csv"
    headers = {**UNSIGNED, "x-amz-copy-source": [quote(source)]}

    response = await sign(client, run_token(issuer, setup), "PUT", uri, headers)

    assert_signed(response, "PUT", uri)


def delete_body(*keys: str) -> str:
    objects = "".join(f"<Object><Key>{key}</Key></Object>" for key in keys)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Delete xmlns="http://s3.amazonaws.com/doc/2006-03-01/">{objects}<Quiet>true</Quiet></Delete>'
    )


async def test_a_run_deletes_files_of_its_volumes_at_once(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    uri = f"{S3}/{setup.prod.bucket}?delete="
    body = delete_body(f"volumes/{setup.prod.volume}/a.csv", f"volumes/{setup.prod.volume}/b/c.csv")
    headers = {"x-amz-content-sha256": [hashlib.sha256(body.encode()).hexdigest()]}

    response = await sign(client, run_token(issuer, setup), "POST", uri, headers, body)

    assert_signed(response, "POST", uri)


# What is refused, whatever the token.


@pytest.mark.parametrize("holder", ["run", "query session"])
async def test_a_token_reaches_no_other_project(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, holder: str
) -> None:
    run = holder == "run"
    bearer = run_token(issuer, setup) if run else query_token(issuer, setup.person)

    # Another project's bucket, even with a volume id of this project.
    for volume in (setup.finance.volume, setup.prod.volume):
        file = url(setup.finance, "a.csv", volume=volume)
        for method in ("GET", "PUT") if run else ("GET",):
            other_bucket = await sign(client, bearer, method, file)
            assert refused(other_bucket) == f"The token reaches no volume {volume} in this bucket"
    # This project's bucket, with another project's volume, or another catalog's.
    for volume in (setup.finance.volume, setup.lab.volume):
        file = url(setup.prod, "a.csv", volume=volume)
        other_volume = await sign(client, bearer, "GET", file)
        assert refused(other_volume) == f"The token reaches no volume {volume} in this bucket"


async def test_a_token_reaches_active_catalogs_only(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, session: AsyncSession
) -> None:
    await session.execute(
        update(CatalogRow).where(CatalogRow.id == setup.lab.id).values(status=CatalogStatus.FAILED)
    )

    for bearer in (run_token(issuer, setup), query_token(issuer, setup.person)):
        response = await sign(client, bearer, "GET", url(setup.lab, "a.csv"))
        assert refused(response) == f"The token reaches no volume {setup.lab.volume} in this bucket"


async def test_an_unknown_volume_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    volume = uuid4()

    response = await sign(
        client, run_token(issuer, setup), "GET", url(setup.prod, "a.csv", volume=volume)
    )

    assert refused(response) == f"The token reaches no volume {volume} in this bucket"


@pytest.mark.parametrize(
    "path",
    [
        # Lakekeeper's table files share the bucket.
        "shop_raw/orders/data/00000.parquet",
        "volumes/",
        "volumes/not-a-uuid/a.csv",
        # Not the canonical form of the id.
        "volumes/{upper}/a.csv",
        "volumes/{id}",
        "volumes/{id}/../{other}/a.csv",
        "volumes/{id}/a/%2e%2e/b.csv",
        "volumes/{id}//a.csv",
        "volumes/{id}/a\\b.csv",
    ],
)
async def test_a_key_outside_a_volume_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, path: str
) -> None:
    key = path.format(
        id=setup.prod.volume, upper=str(setup.prod.volume).upper(), other=setup.lab.volume
    )
    uri = f"{S3}/{setup.prod.bucket}/{quote(key, safe='/~%')}"

    response = await sign(client, run_token(issuer, setup), "GET", uri)

    refused(response)


@pytest.mark.parametrize(
    "query",
    [
        # No prefix: the whole bucket, tables included.
        "list-type=2",
        "list-type=2&prefix=",
        "list-type=2&prefix=volumes%2F",
        "list-type=2&prefix=volumes%2F{id}",
        "list-type=2&prefix=volumes%2F{id}%2F..%2F",
        "list-type=2&prefix=volumes%2F{id}%2F%252e%252e%2F",
        "list-type=2&prefix=shop_raw%2F",
        # Listing versions or uploads is not a list of a volume.
        "versions=&prefix=volumes%2F{id}%2F",
        "uploads=&prefix=volumes%2F{id}%2F",
    ],
)
async def test_a_list_whose_prefix_escapes_its_volume_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, query: str
) -> None:
    uri = f"{S3}/{setup.prod.bucket}?{query.format(id=setup.prod.volume)}"

    response = await sign(client, query_token(issuer, setup.person), "GET", uri)

    refused(response)


@pytest.mark.parametrize(
    ("method", "query"),
    [
        ("HEAD", ""),
        ("GET", "location="),
        ("GET", "policy="),
        ("PUT", ""),
        ("PUT", "policy="),
        ("PUT", "versioning="),
        ("DELETE", ""),
        ("DELETE", "lifecycle="),
    ],
)
async def test_bucket_operations_are_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, method: str, query: str
) -> None:
    uri = f"{S3}/{setup.prod.bucket}" + (f"?{query}" if query else "")

    response = await sign(client, run_token(issuer, setup), method, uri)

    assert refused(response).startswith("Bucket-level operations are not signed")


@pytest.mark.parametrize(
    ("method", "query"),
    [
        ("PUT", "acl="),
        ("GET", "acl="),
        ("PUT", "tagging="),
        ("PUT", "retention="),
        ("PUT", "legal-hold="),
        ("POST", "restore="),
        ("POST", "select=&select-type=2"),
        ("POST", ""),
        ("POST", "uploads=&uploadId=abc"),
    ],
)
async def test_object_settings_are_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, method: str, query: str
) -> None:
    uri = url(setup.prod, "a.csv", query)

    response = await sign(client, run_token(issuer, setup), method, uri)

    refused(response)


@pytest.mark.parametrize(
    "header",
    [
        "x-amz-acl",
        "X-Amz-Grant-Read",
        "x-amz-object-lock-mode",
        "x-amz-bypass-governance-retention",
        "x-amz-security-token",
    ],
)
async def test_headers_giving_rights_or_locks_are_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, header: str
) -> None:
    headers = {**UNSIGNED, header: ["public-read"]}

    response = await sign(
        client,
        run_token(issuer, setup),
        "PUT",
        url(setup.prod, "a.csv"),
        headers,
    )

    assert refused(response) == f"Requests with {header.lower()} are not signed"


@pytest.mark.parametrize(
    "source",
    [
        "{lab_bucket}/volumes/{lab}/a.csv",
        "{bucket}/shop_raw/orders/data/00000.parquet",
        "{bucket}/volumes/{lab}/a.csv",
        "/{bucket}/volumes/{id}/..%2F..%2Fshop_raw%2Fx",
    ],
)
async def test_a_copy_from_outside_the_catalogs_volumes_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, source: str
) -> None:
    copy = source.format(
        lab_bucket=setup.lab.bucket,
        lab=setup.lab.volume,
        bucket=setup.prod.bucket,
        id=setup.prod.volume,
    )
    headers = {**UNSIGNED, "x-amz-copy-source": [copy]}

    response = await sign(
        client,
        run_token(issuer, setup),
        "PUT",
        url(setup.prod, "copy.csv"),
        headers,
    )

    refused(response)


async def test_a_delete_of_keys_outside_the_volumes_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    uri = f"{S3}/{setup.prod.bucket}?delete="
    body = delete_body(f"volumes/{setup.prod.volume}/a.csv", "shop_raw/orders/metadata.json")
    headers = {"x-amz-content-sha256": [hashlib.sha256(body.encode()).hexdigest()]}

    response = await sign(client, run_token(issuer, setup), "POST", uri, headers, body)

    assert refused(response) == "The key is not in a volume: volumes/<volume id>/…"


@pytest.mark.parametrize("payload", [None, "UNSIGNED-PAYLOAD", "0" * 64])
async def test_a_delete_must_sign_its_body(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, payload: str | None
) -> None:
    """Otherwise the run could send RustFS other keys than those checked here."""
    uri = f"{S3}/{setup.prod.bucket}?delete="
    body = delete_body(f"volumes/{setup.prod.volume}/a.csv")
    headers = {"x-amz-content-sha256": [payload]} if payload is not None else {}

    response = await sign(client, run_token(issuer, setup), "POST", uri, headers, body)

    assert "SHA-256 of its body" in refused(response)


@pytest.mark.parametrize(
    "body",
    [
        '<?xml version="1.0"?><!DOCTYPE d [<!ENTITY k "shop_raw/x">]>'
        "<Delete><Object><Key>&k;</Key></Object></Delete>",
        "<Delete><Object><Key>volumes/{id}/a<!-- -->.csv</Key></Object></Delete>",
        "<Delete><Object><Key><![CDATA[volumes/{id}/a.csv]]></Key></Object></Delete>",
        "<Delete><Object><Key>volumes/{id}/a.csv<Key>shop_raw/x</Key></Key></Object></Delete>",
        "<Delete><Object></Object></Delete>",
        "<Delete><Object><Key>volumes/{id}/a.csv</Key></Object>",
    ],
)
async def test_a_delete_body_is_plain_xml_only(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, body: str
) -> None:
    body = body.replace("{id}", str(setup.prod.volume))
    headers = {"x-amz-content-sha256": [hashlib.sha256(body.encode()).hexdigest()]}

    response = await sign(
        client,
        run_token(issuer, setup),
        "POST",
        f"{S3}/{setup.prod.bucket}?delete=",
        headers,
        body,
    )

    refused(response, 400)


@pytest.mark.parametrize(
    "host",
    [
        "http://evil.test:9000",
        "https://s3.test:9000",
        "http://s3.test:9001",
        "http://:pw@s3.test:9000",
    ],
)
async def test_only_requests_to_the_object_storage_are_signed(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, host: str
) -> None:
    uri = url(setup.prod, "a.csv").replace(S3, host)

    response = await sign(client, query_token(issuer, setup.person), "GET", uri)

    assert refused(response).startswith("Only requests to the object storage")


async def test_the_host_signed_is_the_uris(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    """A virtual-host bucket in a Host header must not change what is signed."""
    uri = url(setup.prod, "a.csv")
    headers = {**UNSIGNED, "Host": [f"{setup.lab.bucket}.s3.test:9000"]}

    response = await sign(client, query_token(issuer, setup.person), "GET", uri, headers)

    assert_signed(response, "GET", uri)
    assert "Host" not in response.json()["headers"]


@pytest.mark.parametrize("payload", ["STREAMING-AWS4-HMAC-SHA256-PAYLOAD", "not-a-hash"])
async def test_a_body_hash_the_client_could_not_give_is_refused(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, payload: str
) -> None:
    response = await sign(
        client,
        run_token(issuer, setup),
        "PUT",
        url(setup.prod, "a.csv"),
        {"x-amz-content-sha256": [payload]},
    )

    refused(response, 400)


# Who may ask.


@pytest.mark.parametrize("status", [RunStatus.SUCCEEDED, RunStatus.FAILED, RunStatus.CANCELLED])
async def test_nothing_is_signed_once_the_run_has_ended(
    client: httpx.AsyncClient,
    issuer: Issuer,
    setup: Setup,
    orchestrator: FakeOrchestrator,
    status: RunStatus,
) -> None:
    bearer = run_token(issuer, setup)
    await orchestrator.finish(setup.run_id, status)

    response = await sign(client, bearer, "GET", url(setup.prod, "a.csv"))

    assert refused(response, 401) == f"Run {setup.run_id} is not running"
    assert response.headers["www-authenticate"] == "Bearer"


async def test_nothing_is_signed_once_the_run_is_cancelled(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    bearer = run_token(issuer, setup)
    assert (await client.post(f"{PROJECT}/runs/{setup.run_id}/cancel")).status_code == 200

    response = await sign(client, bearer, "GET", url(setup.prod, "a.csv"))

    assert refused(response, 401) == f"Run {setup.run_id} was cancelled"


async def test_only_tokens_of_runs_and_query_sessions_are_accepted(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    uri = url(setup.prod, "a.csv")
    refusal = "Only tokens of runs and query sessions are accepted"
    person, account = setup.person, setup.account
    writer = replace(account, access=Access.WRITE)
    run, query = {"run_id": setup.run_id}, {"query": True}

    def issue(
        subject: object, claims: dict[str, Any], audience: str = CATALOG_SERVER_AUDIENCE
    ) -> str:
        return issuer.issue(str(subject), audience, timedelta(minutes=5), claims).value

    for subject, claims in (
        # Neither a run's nor a query session's.
        (person, {}),
        (writer, {}),
        ("ternakdata", {}),
        ("ternakdata", run),
        ("ternakdata", query),
        # A run signs in as a service account that writes.
        (person, run),
        (person, run | query),
        (replace(person, access=Access.WRITE), run),
        (account, run),
        # A query session only ever reads.
        (writer, query),
    ):
        assert refused(await sign(client, issue(subject, claims), "GET", uri), 401) == refusal
    for bearer in (issue(person, query, "elsewhere"), "not-a-token", None):
        refused(await sign(client, bearer, "GET", uri), 401)


@pytest.mark.parametrize("holder", ["run", "query session"])
async def test_nothing_is_signed_for_a_service_account_once_it_is_disabled(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, holder: str
) -> None:
    run, query = run_token(issuer, setup), query_token(issuer, setup.account)
    bearer, uri = run if holder == "run" else query, url(setup.prod, "a.csv")
    refusal = "The token's service account is disabled"

    assert (await client.patch(setup.etl, json={"enabled": False})).status_code == 200
    assert refused(await sign(client, bearer, "GET", uri), 401) == refusal
    located = await client.get(
        f"{LOCATE}/prod/files/landing", headers={"Authorization": f"Bearer {bearer}"}
    )
    assert refused(located, 401) == refusal

    assert (await client.patch(setup.etl, json={"enabled": True})).status_code == 200
    assert_signed(await sign(client, bearer, "GET", uri), "GET", uri)


@pytest.mark.parametrize("while_down", [False, True])
async def test_nothing_is_signed_for_who_left(
    client: httpx.AsyncClient,
    issuer: Issuer,
    setup: Setup,
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    while_down: bool,
) -> None:
    bot = (await client.post(f"{PROJECT}/service-accounts", json={"name": "bot"})).json()["id"]
    await give(client, "bot", "read", "prod")
    account = (await session.scalars(select(User).where(User.name == "bot"))).one()
    uri = url(setup.prod, "a.csv")
    person = query_token(issuer, setup.person)
    robot = query_token(issuer, replace(setup.account, user_id=account.id))
    for token in (person, robot):
        assert_signed(await sign(client, token, "GET", uri), "GET", uri)

    catalog_server.fail = while_down
    for path in (f"members/{setup.person.user_id}", f"service-accounts/{bot}"):
        left = await client.delete(f"{PROJECT}/{path}")
        assert left.status_code == (202 if while_down else 204)

    refused(await sign(client, person, "GET", uri))
    refused(await sign(client, robot, "GET", uri), 401)
    # Max is still in project finance.
    finance = await session.scalar(select(Project.id).where(Project.display_name == "finance"))
    assert finance is not None
    there = query_token(issuer, replace(setup.person, project_id=finance))
    uri = url(setup.finance, "a.csv")
    assert_signed(await sign(client, there, "GET", uri), "GET", uri)


# Where a volume's files are.


async def test_a_token_that_reaches_the_catalog_locates_its_volumes(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    run, query = run_token(issuer, setup), query_token(issuer, setup.person)
    for bearer in (run, query):
        response = await client.get(
            f"{LOCATE}/prod/files/landing", headers={"Authorization": f"Bearer {bearer}"}
        )

        assert response.status_code == 200, response.text
        assert response.json() == {
            "bucket": setup.prod.bucket,
            "prefix": f"volumes/{setup.prod.volume}/",
            "endpoint": S3,
            "region": RUN_ENVIRONMENT.storage_region,
        }


async def test_a_volume_is_located_only_where_the_token_reaches_it(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup
) -> None:
    books = {"display_name": "books", "sql_name": "books"}
    await client.post("/api/v1/projects/@finance/catalogs", json=books)
    auth = {"Authorization": f"Bearer {run_token(issuer, setup)}"}

    other_project = await client.get(f"{LOCATE}/books/files/landing", headers=auth)
    unknown = await client.get(f"{LOCATE}/lab/files/nothing", headers=auth)
    bad_name = await client.get(f"{LOCATE}/lab/files/no-dash", headers=auth)

    assert refused(other_project) == "The token reaches no volume 'books.files.landing'"
    assert refused(unknown, 404) == "Catalog 'lab' has no volume files.nothing"
    assert bad_name.status_code == 422


async def test_a_token_locates_volumes_of_its_own_project(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, session: AsyncSession
) -> None:
    """Both projects have a catalog prod."""
    finance = await session.scalar(select(Project.id).where(Project.display_name == "finance"))
    assert finance is not None
    for subject, catalog in (
        (setup.person, setup.prod),
        (replace(setup.person, project_id=finance), setup.finance),
    ):
        response = await client.get(
            f"{LOCATE}/prod/files/landing",
            headers={"Authorization": f"Bearer {query_token(issuer, subject)}"},
        )

        assert response.json()["bucket"] == catalog.bucket
        assert response.json()["prefix"] == f"volumes/{catalog.volume}/"


async def test_a_volume_is_located_only_with_a_live_token(
    client: httpx.AsyncClient, issuer: Issuer, setup: Setup, orchestrator: FakeOrchestrator
) -> None:
    bearer = run_token(issuer, setup)
    await orchestrator.finish(setup.run_id, RunStatus.SUCCEEDED)

    ended = await client.get(
        f"{LOCATE}/prod/files/landing", headers={"Authorization": f"Bearer {bearer}"}
    )
    anonymous = await client.get(f"{LOCATE}/prod/files/landing")

    assert refused(ended, 401) == f"Run {setup.run_id} is not running"
    refused(anonymous, 401)
