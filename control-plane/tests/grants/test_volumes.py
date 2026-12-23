"""Grants on one volume: the control plane itself keeps to them."""

from typing import Any

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import Access
from control_plane.volumes.models import Volume
from tests.conftest import FakeCatalogServer, grant_object
from tests.grants.conftest import PROJECT, Lab

pytestmark = pytest.mark.anyio

VOLUMES = f"{PROJECT}/catalogs/lab/volumes"
FILES = "volume://lab/ops/files"


@pytest.fixture(autouse=True)
async def files(lab: Lab) -> None:
    """Volume files of namespace ops."""
    await create(lab.client)


async def create(client: httpx.AsyncClient, namespace: str = "ops", name: str = "files") -> None:
    made = await client.post(VOLUMES, json={"namespace": namespace, "name": name})
    assert made.status_code == 201, made.text


@pytest.mark.parametrize("to", ["person", "service_account", "all_people"])
async def test_it_works_at_once_and_reaches_no_catalog_server(
    lab: Lab, catalog_server: FakeCatalogServer, to: str
) -> None:
    before = dict(catalog_server.subject_access)
    catalog_server.fail = True

    grant = await lab.give(FILES, "read", to)

    assert (grant["object"], grant["state"]) == (grant_object(FILES), "applied")
    assert await lab.grants() == [grant]
    assert (await lab.client.get(f"{PROJECT}/grants/waiting")).json() == []
    await lab.take(grant)
    assert await lab.grants() == []
    assert catalog_server.subject_access == before


async def test_another_access_changes_the_grant(lab: Lab) -> None:
    first = await lab.give(FILES, "write")

    second = await lab.give(FILES, "read")

    assert (second["id"], second["access"], second["state"]) == (first["id"], "read", "applied")
    assert len(await lab.grants()) == 1
    assert (await lab.client.get(f"{PROJECT}/grants/waiting")).json() == []


async def test_it_is_not_a_grant_on_the_catalog(lab: Lab) -> None:
    on_volume = await lab.give(FILES, "write")
    on_table = await lab.give("lab.ops.files", "read")
    on_catalog = await lab.give("lab", "read")

    assert {grant["id"] for grant in await lab.grants()} == {
        grant["id"] for grant in (on_volume, on_table, on_catalog)
    }
    await lab.take(on_catalog)
    assert {grant["id"] for grant in await lab.grants()} == {on_volume["id"], on_table["id"]}


async def test_all_people_cannot_write(lab: Lab) -> None:
    assert (await lab.put(FILES, "write", "all_people")).status_code == 422


async def test_it_stays_with_a_renamed_volume_and_goes_with_a_deleted_one(lab: Lab) -> None:
    grant = await lab.give(FILES)

    await lab.client.patch(f"{VOLUMES}/ops/files", json={"name": "inbox"})
    # Another one takes the name.
    await create(lab.client)

    (renamed,) = await lab.grants()
    assert renamed == grant | {"object": grant_object("volume://lab/ops/inbox")}

    deleted = await lab.client.delete(f"{VOLUMES}/ops/inbox", params={"confirm_name": "inbox"})
    assert deleted.status_code == 204, deleted.text
    assert await lab.grants() == []


@pytest.mark.parametrize("name", ["volume://lab/ops/nothing", "volume://lab/raw/files"])
async def test_the_volume_must_exist(lab: Lab, name: str) -> None:
    refused = await lab.put(name)

    path = name.removeprefix("volume://").replace("/", ".")
    assert (refused.status_code, refused.json()["detail"]) == (404, f"Volume '{path}' not found")


async def test_its_namespace_is_compared_without_case(lab: Lab) -> None:
    await create(lab.client, "Mixed")

    given = await lab.give("volume://lab/mixed/files")

    assert given["object"]["namespace"] == ["mixed"]
    assert (await lab.client.get(f"{VOLUMES}/mixed/files")).status_code == 200
    again = await lab.client.post(VOLUMES, json={"namespace": "MIXED", "name": "files"})
    assert again.status_code == 409


async def test_the_database_keeps_it_apart_from_other_grants(
    lab: Lab, session: AsyncSession
) -> None:
    await lab.give(FILES, to="all_people")
    catalog = (await session.scalars(select(Catalog))).one()
    volume = (await session.scalars(select(Volume))).one()
    wrong: tuple[dict[str, Any], ...] = ({}, {"namespace": "ops"}, {"applied_to": "lab"})

    for fields in wrong:
        with pytest.raises(IntegrityError):
            async with session.begin_nested():
                session.add(
                    Grant(
                        project_id=catalog.project_id,
                        catalog_id=catalog.id,
                        all_people=True,
                        volume_id=volume.id,
                        access=Access.READ,
                        **fields,
                    )
                )
