"""The MySQL example, `examples/source-mysql/init.sql`, loaded into a database of its own on
the server at MYSQL_URL (a login that may create databases), and dropped at the end."""

import os
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pymysql
import pytest
from sqlalchemy.engine import make_url

from ternakdata_connectors.testing import Live

INIT = Path(__file__).parents[4] / "examples" / "source-mysql" / "init.sql"


@contextmanager
def start() -> Generator[Live]:
    if "MYSQL_URL" not in os.environ:
        pytest.fail("Set MYSQL_URL to a MySQL server the tests may create a database in")
    url = make_url(os.environ["MYSQL_URL"])
    assert url.host and url.username and url.password
    port = url.port or 3306

    # The tests log in as MYSQL_URL's user, so the file's user and grant are left out.
    seed = INIT.read_text(encoding="utf-8").split("CREATE USER", 1)[0]
    database = f"contract_{uuid4().hex[:8]}"
    connection = pymysql.connect(
        host=url.host, port=port, user=url.username, password=url.password, autocommit=True
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE `{database}`")
            cursor.execute(f"USE `{database}`")
            for statement in seed.split(";"):
                if statement.strip():
                    cursor.execute(statement)
        yield Live(
            settings={
                "host": url.host,
                "port": port,
                "database": database,
                "user": url.username,
            },
            secret=url.password,
            wrong_secret="wrong-password",
            source={"tables": [{"name": "customers", "mode": "replace"}]},
            table="customers",
        )
    finally:
        with connection.cursor() as cursor:
            cursor.execute(f"DROP DATABASE IF EXISTS `{database}`")
        connection.close()
