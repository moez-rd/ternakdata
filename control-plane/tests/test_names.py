import uuid
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from control_plane import ids
from control_plane.ids import short_id

PROJECTS = "/api/v1/projects"
SALES = f"{PROJECTS}/@Sales"
TARGET = {"catalog": "lab", "namespace": "raw", "run_as_id": "@etl"}
INGESTION = TARGET | {
    "connection_id": "@Shop",
    "source": {"kind": "postgres", "tables": [{"name": "orders", "mode": "replace"}]},
}
TRANSFORMATION = TARGET | {
    "kind": "dbt",
    "code": {"kind": "git", "url": "https://git.example.com/analytics.git"},
}
CONNECTION = {
    "kind": "postgres",
    "settings": {"host": "db.internal", "database": "shop", "user": "reader"},
    "secret": "s3cret",
}
ENDPOINT = {"run_as_id": "@etl", "sql": "SELECT * FROM lab.shop.orders", "parameters": []}

# Where each kind of thing is created, and what it takes besides its name.
KINDS = [
    pytest.param(PROJECTS, {}, "project", id="project"),
    pytest.param(f"{SALES}/connections", CONNECTION, "connection", id="connection"),
    pytest.param(f"{SALES}/ingestions", INGESTION, "ingestion", id="ingestion"),
    pytest.param(f"{SALES}/transformations", TRANSFORMATION, "transformation", id="transformation"),
    pytest.param(
        f"{SALES}/jobs", {"target": {"kind": "ingestion", "id": "@Shop"}}, "job", id="job"
    ),
    pytest.param(f"{SALES}/endpoints", ENDPOINT, "endpoint", id="endpoint"),
    pytest.param(f"{SALES}/collections", {}, "collection", id="collection"),
]


async def create(client: httpx.AsyncClient, url: str, name: str, **body: Any) -> dict[str, Any]:
    response = await client.post(url, json=body | {"display_name": name})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
async def sales(client: httpx.AsyncClient) -> None:
    """Project Sales with what the kinds need: a catalog, a connection and an
    ingestion."""
    await create(client, PROJECTS, "Sales")
    await client.post(f"{SALES}/service-accounts", json={"name": "etl"})
    await create(client, f"{SALES}/catalogs", "Lab", sql_name="lab")
    await create(client, f"{SALES}/connections", "Shop", **CONNECTION)
    await create(client, f"{SALES}/ingestions", "Shop", **INGESTION)


@pytest.mark.anyio
@pytest.mark.usefixtures("sales")
@pytest.mark.parametrize(("url", "body", "noun"), KINDS)
async def test_names_are_unique_whatever_the_case(
    client: httpx.AsyncClient, url: str, body: dict[str, Any], noun: str
) -> None:
    await create(client, url, "All Orders", **body)
    other = await create(client, url, "Other", **body)
    taken = {
        "detail": f"Another {noun} is named 'All Orders': choose another name",
        "field": "display_name",
    }

    again = await client.post(url, json=body | {"display_name": "ALL orders"})
    renamed = await client.patch(f"{url}/{other['id']}", json={"display_name": "all orders"})
    recased = await client.patch(f"{url}/{other['id']}", json={"display_name": "OTHER"})

    assert (again.status_code, again.json()) == (409, taken)
    assert (renamed.status_code, renamed.json()) == (409, taken)
    assert (recased.status_code, recased.json()["display_name"]) == (200, "OTHER")
    assert recased.json()["id"] == other["id"]


@pytest.mark.anyio
@pytest.mark.usefixtures("sales")
async def test_catalogs_have_a_name_and_a_name_in_sql_of_their_own(
    client: httpx.AsyncClient,
) -> None:
    url = f"{SALES}/catalogs"

    same_name = await client.post(url, json={"display_name": "LAB", "sql_name": "other"})
    same_sql_name = await client.post(url, json={"display_name": "Other", "sql_name": "lab"})

    assert (same_name.status_code, same_name.json()["field"]) == (409, "display_name")
    assert (same_sql_name.status_code, same_sql_name.json()["field"]) == (409, "sql_name")


@pytest.mark.anyio
@pytest.mark.usefixtures("sales")
async def test_an_ingestion_and_a_transformation_may_share_a_name(
    client: httpx.AsyncClient,
) -> None:
    await create(client, f"{SALES}/transformations", "Shop", **TRANSFORMATION)


@pytest.mark.anyio
@pytest.mark.usefixtures("sales")
async def test_runs_and_jobs_name_their_target(client: httpx.AsyncClient) -> None:
    ingestion = (await client.get(f"{SALES}/ingestions/@Shop")).json()
    target = {"kind": "ingestion", "id": ingestion["id"], "display_name": "Shop"}
    job = await create(
        client, f"{SALES}/jobs", "Nightly", target={"kind": "ingestion", "id": "@Shop"}
    )
    run = await client.post(f"{SALES}/ingestions/@Shop/runs", json={})

    assert job["target"] == target
    assert run.json()["target"] == target


@pytest.mark.anyio
async def test_an_id_that_is_taken_is_made_again(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = uuid.uuid7(), uuid.uuid7()
    # Made at another moment, but with the same last segment.
    alike = uuid.UUID(int=first.int ^ (1 << 100))
    # Each project's shared workspace takes one too.
    made = iter([first, uuid.uuid7(), alike, second, uuid.uuid7()])
    monkeypatch.setattr(ids, "uuid", SimpleNamespace(uuid7=lambda: next(made), UUID=uuid.UUID))

    sales = await create(client, PROJECTS, "Sales")
    finance = await create(client, PROJECTS, "Finance")

    assert short_id(alike) == short_id(first)
    assert [sales["id"], finance["id"]] == [str(first)[-12:], str(second)[-12:]]
