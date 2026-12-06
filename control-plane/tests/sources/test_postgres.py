"""PostgresSources against a real database: the control plane's own (DATABASE_URL)."""

from dataclasses import replace

import pytest
from sqlalchemy.engine import make_url

from control_plane.ports import PostgresLogin, SourceError
from control_plane.settings import get_settings
from control_plane.sources.postgres import PostgresSources

pytestmark = pytest.mark.anyio


@pytest.fixture
def login() -> PostgresLogin:
    url = make_url(get_settings().database_url)
    assert url.host and url.database and url.username and url.password
    return PostgresLogin(
        host=url.host,
        port=url.port or 5432,
        database=url.database,
        user=url.username,
        password=str(url.password),
        sslmode="disable",
    )


async def test_check(login: PostgresLogin) -> None:
    await PostgresSources().check(login)


async def test_list_tables(login: PostgresLogin) -> None:
    tables = {t.name: t for t in await PostgresSources().list_tables(login, "public")}

    projects = tables["projects"]
    assert [c.name for c in projects.columns][:3] == ["id", "slug", "display_name"]
    assert projects.primary_key == ["id"]
    slug = next(c for c in projects.columns if c.name == "slug")
    assert (slug.type, slug.nullable) == ("character varying(40)", False)
    # Composite keys come in key order.
    assert tables["project_members"].primary_key == ["project_id", "user_id"]


async def test_unknown_schema_has_no_tables(login: PostgresLogin) -> None:
    assert await PostgresSources().list_tables(login, "no_such_schema") == []


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"password": "wrong"}, "refused the user name or password"),
        ({"database": "no_such_database"}, "has no database 'no_such_database'"),
        ({"port": 1}, "Could not connect to"),
        ({"host": "no-such-host.invalid"}, "Could not connect to"),
    ],
)
async def test_failures_say_why(login: PostgresLogin, change: dict, message: str) -> None:
    with pytest.raises(SourceError, match=message) as error:
        await PostgresSources().check(replace(login, **change))

    assert login.password not in str(error.value)
