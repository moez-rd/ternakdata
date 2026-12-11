"""PostgresProbe against a real database at DATABASE_URL, in a schema of its own."""

import os
from collections.abc import AsyncIterator
from typing import Any
from uuid import uuid4

import asyncpg
import pytest
from sqlalchemy.engine import make_url

from ternakdata_connectors.base import SourceError
from ternakdata_connectors.postgres.models import PostgresSettings
from ternakdata_connectors.postgres.probe import PostgresProbe

pytestmark = pytest.mark.anyio

Login = tuple[PostgresSettings, str]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def login() -> Login:
    url = make_url(os.environ["DATABASE_URL"])
    assert url.host and url.database and url.username and url.password
    settings = PostgresSettings(
        host=url.host,
        port=url.port or 5432,
        database=url.database,
        user=url.username,
        sslmode="disable",
    )
    return settings, str(url.password)


@pytest.fixture
async def schema(login: Login) -> AsyncIterator[str]:
    settings, password = login
    name = f"probe_{uuid4().hex[:8]}"
    db = await asyncpg.connect(
        host=settings.host,
        port=settings.port,
        database=settings.database,
        user=settings.user,
        password=password,
    )
    try:
        await db.execute(f"""
            CREATE SCHEMA {name};
            CREATE TABLE {name}.projects (
                id uuid PRIMARY KEY, slug varchar(40) NOT NULL, display_name text
            );
            CREATE TABLE {name}.project_members (
                user_id uuid, project_id uuid, role text, PRIMARY KEY (project_id, user_id)
            );
        """)
        yield name
    finally:
        await db.execute(f"DROP SCHEMA IF EXISTS {name} CASCADE")
        await db.close()


async def test_check(login: Login) -> None:
    await PostgresProbe().check(*login)


async def test_list_objects(login: Login, schema: str) -> None:
    tables = {t.name: t for t in await PostgresProbe().list_objects(*login, schema)}

    projects = tables["projects"]
    assert [c.name for c in projects.columns][:3] == ["id", "slug", "display_name"]
    assert projects.primary_key == ["id"]
    slug = next(c for c in projects.columns if c.name == "slug")
    assert (slug.type, slug.nullable) == ("character varying(40)", False)
    # Composite keys come in key order.
    assert tables["project_members"].primary_key == ["project_id", "user_id"]


async def test_unknown_schema_has_no_tables(login: Login) -> None:
    assert await PostgresProbe().list_objects(*login, "no_such_schema") == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"password": "wrong"}, "refused the user name or password"),
        ({"database": "no_such_database"}, "has no database 'no_such_database'"),
        ({"port": 1}, "Could not connect to"),
        ({"host": "no-such-host.invalid"}, "Could not connect to"),
    ],
)
async def test_failures_say_why(login: Login, change: dict[str, Any], message: str) -> None:
    settings, password = login
    wrong = change.pop("password", password)

    with pytest.raises(SourceError, match=message) as error:
        await PostgresProbe().check(settings.model_copy(update=change), wrong)

    assert password not in str(error.value)
