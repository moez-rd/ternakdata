from typing import Any

import pytest
from pydantic import ValidationError

from ternakdata_connectors.postgres.models import PostgresSettings, PostgresSource, PostgresTable
from ternakdata_connectors.postgres.read import postgres_url
from ternakdata_connectors.sql import hints

PASSWORD = "p@ss:w/rd?#"


@pytest.mark.parametrize(
    ("table", "message"),
    [
        ({"name": "orders", "mode": "merge", "cursor": "updated_at"}, "merge needs a primary_key"),
        ({"name": "orders", "mode": "merge", "primary_key": ["id"]}, "merge needs a cursor"),
        ({"name": "orders", "mode": "replace", "cursor": "updated_at"}, "takes no cursor"),
        ({"name": "orders", "mode": "upsert"}, "mode"),
        ({"name": "orders; drop", "mode": "replace"}, "pattern"),
    ],
)
def test_invalid_tables(table: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        PostgresSource.model_validate({"tables": [table]})


def test_a_table_is_listed_once() -> None:
    table = {"name": "orders", "mode": "replace"}

    with pytest.raises(ValidationError, match="once"):
        PostgresSource.model_validate({"tables": [table, table]})


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (PostgresTable(name="t", mode="replace"), {"write_disposition": "replace"}),
        (PostgresTable(name="t", mode="append"), {"write_disposition": "append"}),
        (
            PostgresTable(name="t", mode="merge", primary_key=["id"], cursor="updated_at"),
            {
                "primary_key": ["id"],
                "write_disposition": {"disposition": "merge", "strategy": "upsert"},
            },
        ),
    ],
)
def test_hints(table: PostgresTable, expected: dict[str, Any]) -> None:
    result = hints(table)
    cursor = result.pop("incremental", None)

    assert result == expected
    assert (cursor.cursor_path if cursor else None) == table.cursor


def test_the_password_is_escaped_in_the_url() -> None:
    settings = PostgresSettings(host="db.example.com", database="shop", user="reader")

    url = postgres_url(settings, PASSWORD)

    assert url.password == PASSWORD
    assert url.render_as_string(hide_password=False).startswith(
        "postgresql+psycopg://reader:p%40ss%3Aw%2Frd%3F%23@db.example.com:5432/shop"
    )
    assert url.query["sslmode"] == "prefer"
    assert url.query["connect_timeout"] == "10"
