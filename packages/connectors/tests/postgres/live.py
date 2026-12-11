"""The PostgreSQL example, `examples/source-postgres/init.sql`, loaded into a schema of its
own on the server at DATABASE_URL, and dropped at the end."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql
from sqlalchemy.engine import make_url

from ternakdata_connectors.testing import Live

INIT = Path(__file__).parents[4] / "examples" / "source-postgres" / "init.sql"


@contextmanager
def start() -> Generator[Live]:
    if "DATABASE_URL" not in os.environ:
        pytest.fail("Set DATABASE_URL to a PostgreSQL server the tests may create a schema in")
    url = make_url(os.environ["DATABASE_URL"])
    assert url.host and url.database and url.username and url.password

    # The tests log in as DATABASE_URL's user, so the file's role and grants are left out.
    seed = INIT.read_text(encoding="utf-8").split("CREATE ROLE", 1)[0]
    name = f"contract_{uuid4().hex[:8]}"
    schema = sql.Identifier(name)
    with psycopg.connect(
        host=url.host,
        port=url.port or 5432,
        dbname=url.database,
        user=url.username,
        password=url.password,
        autocommit=True,
    ) as database:
        database.execute(sql.SQL("CREATE SCHEMA {}").format(schema))
        try:
            database.execute(sql.SQL("SET search_path TO {}").format(schema))
            database.execute(seed.encode())
            yield Live(
                settings={
                    "host": url.host,
                    "port": url.port or 5432,
                    "database": url.database,
                    "user": url.username,
                    "sslmode": "disable",
                },
                secret=url.password,
                wrong_secret="wrong-password",
                source={
                    "db_schema": name,
                    "tables": [{"name": "customers", "mode": "replace"}],
                },
                table="customers",
            )
        finally:
            database.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))
