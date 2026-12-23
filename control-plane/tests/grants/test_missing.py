"""The grants that targets and query endpoints say their run-as account lacks."""

from typing import Any

import httpx
import pytest

from tests.conftest import FakeCatalogServer, grant_object
from tests.grants.conftest import PROJECT, Lab

pytestmark = pytest.mark.anyio

GIT = {"kind": "git", "url": "https://git.example.com/jobs.git"}
POSTGRES = {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]}
S3 = {"kind": "s3", "files": [{"name": "pdfs", "prefix": "invoices", "glob": "**/*.pdf"}]}
FROM_VOLUME = {
    "kind": "volume",
    "volume": "lab.ops.files",
    "tables": [{"name": "orders", "path": "orders", "glob": "*.csv", "format": "csv"}],
}
FILES = "volume://lab/ops/files"


async def add(lab: Lab, path: str, **body: Any) -> str:
    """Creates it. Its URL."""
    made = await lab.client.post(f"{PROJECT}/{path}", json=body)
    assert made.status_code == 201, made.text
    return f"{PROJECT}/{path}/{made.json().get('id')}"


async def add_files(lab: Lab) -> None:
    await add(lab, "catalogs/lab/volumes", namespace="ops", name="files")


async def transformation(lab: Lab, namespace: str = "ops") -> str:
    place = {"catalog": "lab", "namespace": namespace, "run_as_id": "@etl"}
    return await add(lab, "transformations", display_name="nightly", kind="dbt", code=GIT, **place)


async def ingestion(lab: Lab, source: dict[str, Any], **place: Any) -> str:
    settings = {
        "postgres": {"host": "db", "database": "shop", "user": "reader"},
        "s3": {"bucket": "shop-files", "access_key_id": "reader"},
    }.get(source["kind"])
    if settings is not None:
        await add(
            lab,
            "connections",
            display_name="shop",
            kind=source["kind"],
            settings=settings,
            secret="s3cret",
        )
        place["connection_id"] = "@shop"
    return await add(
        lab,
        "ingestions",
        display_name="Shop",
        source=source,
        catalog="lab",
        run_as_id="@etl",
        **place,
    )


async def endpoint(lab: Lab, sql: str) -> str:
    return await add(lab, "endpoints", display_name="orders", sql=sql, run_as_id="@etl")


async def missing(lab: Lab, url: str) -> list[tuple[str, dict[str, Any]]]:
    """The access and object of each grant that it says is missing, alone and in the list."""
    read = await lab.client.get(url)
    assert read.status_code == 200, read.text
    listed = (await lab.client.get(url.rsplit("/", 1)[0])).json()
    assert [each["missing_grants"] for each in listed] == [read.json()["missing_grants"]]
    return [(grant["access"], grant["object"]) for grant in read.json()["missing_grants"]]


def lacks(access: str, *names: str) -> list[tuple[str, dict[str, Any]]]:
    return [(access, grant_object(name)) for name in names]


async def test_a_saved_target_names_the_grant_it_lacks(lab: Lab) -> None:
    place = {"catalog": "lab", "namespace": "Ops", "run_as_id": "@etl"}
    made = await lab.client.post(
        f"{PROJECT}/transformations",
        json={"display_name": "nightly", "kind": "dbt", "code": GIT} | place,
    )

    assert made.status_code == 201, made.text
    assert made.json()["missing_grants"] == [
        {
            "access": "write",
            "object": grant_object("lab.ops"),
            "message": "Service account 'etl' has no write access to namespace 'lab.Ops'. An "
            "owner of the project can give it on the Access page",
        }
    ]


async def test_the_warning_follows_the_grants_of_the_account(lab: Lab) -> None:
    nightly = await transformation(lab)

    read_only = await lab.give("lab", "read")
    assert await missing(lab, nightly) == lacks("write", "lab.ops")
    await lab.take(read_only)

    for on in ("lab", "lab.ops"):
        grant = await lab.give(on, "write")
        assert await missing(lab, nightly) == []
        await lab.take(grant)
        assert await missing(lab, nightly) == lacks("write", "lab.ops")

    # A run asks for the whole namespace.
    await lab.give("lab.ops.orders", "write")
    assert await missing(lab, nightly) == lacks("write", "lab.ops")


async def test_the_warning_follows_groups(lab: Lab) -> None:
    nightly = await transformation(lab)
    group = await lab.group("Pipelines", "service_account")

    await lab.give("lab.ops", "write", to="Pipelines")
    assert await missing(lab, nightly) == []

    await lab.client.delete(f"{group}/members/{await lab.user_id('service_account')}")
    assert await missing(lab, nightly) == lacks("write", "lab.ops")


async def test_all_people_give_an_account_nothing(lab: Lab) -> None:
    orders = await endpoint(lab, "SELECT * FROM lab.ops.orders")

    await lab.give("lab", "read", to="all_people")

    assert await missing(lab, orders) == lacks("read", "lab.ops.orders")


async def test_another_account_changes_the_warning(lab: Lab) -> None:
    nightly = await transformation(lab)
    await lab.give("lab.ops", "write")
    await lab.client.post(f"{PROJECT}/service-accounts", json={"name": "other"})

    changed = await lab.client.patch(nightly, json={"run_as_id": "@other"})

    (grant,) = changed.json()["missing_grants"]
    assert "'other' has no write access" in grant["message"]


async def test_a_grant_that_waits_for_the_catalog_server_is_not_missing(
    lab: Lab, catalog_server: FakeCatalogServer
) -> None:
    nightly = await transformation(lab)
    catalog_server.fail = True

    given = await lab.put("lab.ops", "write")

    assert given.json()["state"] == "not_applied"
    assert await missing(lab, nightly) == []


async def test_an_ingestion_into_tables(lab: Lab) -> None:
    shop = await ingestion(lab, POSTGRES, namespace="landing")

    assert await missing(lab, shop) == lacks("write", "lab.landing")
    await lab.give("lab.landing", "write")
    assert await missing(lab, shop) == []


async def test_an_ingestion_into_a_volume(lab: Lab) -> None:
    await add_files(lab)
    shop = await ingestion(lab, S3, namespace="ops", volume="files", folder="shop")

    assert await missing(lab, shop) == lacks("write", FILES)
    await lab.give(FILES, "read")
    assert await missing(lab, shop) == lacks("write", FILES)
    await lab.give(FILES, "write")
    assert await missing(lab, shop) == []


async def test_an_ingestion_from_a_volume_reads_it_too(lab: Lab) -> None:
    await add_files(lab)
    shop = await ingestion(lab, FROM_VOLUME, namespace="landing")

    assert await missing(lab, shop) == [
        *lacks("read", FILES),
        *lacks("write", "lab.landing"),
    ]
    await lab.give("lab.ops", "read")
    assert await missing(lab, shop) == lacks("write", "lab.landing")


async def test_an_endpoint_names_each_table_it_cannot_read(lab: Lab) -> None:
    orders = await endpoint(
        lab,
        "WITH recent AS (SELECT * FROM lab.ops.orders) SELECT * FROM recent "
        "JOIN lab.OPS.Orders USING (id) JOIN lab.raw.events USING (id)",
    )

    assert sorted(await missing(lab, orders), key=str) == sorted(
        lacks("read", "lab.ops.orders", "lab.raw.events"), key=str
    )
    table = await lab.give("lab.ops.orders")
    assert await missing(lab, orders) == lacks("read", "lab.raw.events")
    await lab.give("lab.raw", "write")
    assert await missing(lab, orders) == []
    await lab.take(table)
    assert await missing(lab, orders) == lacks("read", "lab.ops.orders")


async def test_a_grant_on_a_table_to_come_is_not_missing(lab: Lab) -> None:
    """Giving it must take the warning away: there is nothing more to give."""
    orders = await endpoint(lab, "SELECT * FROM lab.ops.later")

    given = await lab.give("lab.ops.later")

    assert given["state"] == "waiting_for_object"
    assert await missing(lab, orders) == []


async def test_an_endpoint_that_reads_files_of_a_volume(lab: Lab) -> None:
    await add_files(lab)
    files = await endpoint(lab, "SELECT path FROM binaryFile.`volume://lab/ops/files/a/`")

    assert await missing(lab, files) == lacks("read", FILES)
    await lab.give(FILES)
    assert await missing(lab, files) == []


async def test_a_metadata_table_needs_the_table_it_is_about(lab: Lab) -> None:
    history = await endpoint(lab, "SELECT * FROM lab.ops.orders.snapshots")

    assert await missing(lab, history) == lacks("read", "lab.ops.orders")
    await lab.give("lab.ops.orders")
    assert await missing(lab, history) == []


@pytest.mark.parametrize("name", ["branch_audit", "changes"])
async def test_a_branch_or_the_changes_need_the_table(lab: Lab, name: str) -> None:
    orders = await endpoint(lab, f"SELECT * FROM lab.ops.orders.{name}")

    assert await missing(lab, orders) == lacks("read", "lab.ops.orders")
    await lab.give("lab.ops.orders")
    assert await missing(lab, orders) == []


async def test_a_table_named_as_metadata_needs_its_own_namespace(lab: Lab) -> None:
    """lab.ops.crm.files may be table files of namespace ops.crm."""
    files = await endpoint(lab, "SELECT * FROM lab.ops.crm.files")

    await lab.put("lab.ops.crm")

    assert await missing(lab, files) == []


async def test_a_table_and_its_metadata_warn_once(lab: Lab) -> None:
    sql = "SELECT 1 FROM lab.ops.orders CROSS JOIN lab.ops.orders.snapshots"
    both = await endpoint(lab, sql)

    assert await missing(lab, both) == lacks("read", "lab.ops.orders")


async def test_a_name_that_no_grant_can_hold_asks_for_the_catalog(lab: Lab) -> None:
    odd = await endpoint(lab, "SELECT * FROM lab.`a.b`.orders")

    assert await missing(lab, odd) == lacks("read", "lab")


async def test_what_is_gone_is_no_missing_grant(lab: Lab, client: httpx.AsyncClient) -> None:
    await add_files(lab)
    files = await endpoint(lab, "SELECT path FROM binaryFile.`volume://lab/ops/files/a/`")

    deleted = await client.delete(f"{PROJECT}/catalogs/lab/volumes/ops/files?confirm_name=files")

    assert deleted.status_code == 204, deleted.text
    assert await missing(lab, files) == []
