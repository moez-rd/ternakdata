import json
import subprocess
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from ingest_runner.ingest import _hints, _postgres_url, _refresh
from ingest_runner.main import _safe_message
from ingest_runner.spec import RunSpec, TableSpec

PASSWORD = "p@ss:w/rd?#"


def spec(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "pipeline": "p_01a24b26",
        "source": {
            "host": "db.example.com",
            "database": "shop",
            "user": "reader",
            "password": PASSWORD,
        },
        "tables": [
            {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"}
        ],
        "target": {
            "catalog_uri": "http://lakekeeper:8181/catalog",
            "warehouse": "01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/lab",
            "namespace": "shop_raw",
            "bucket": "ternakdata-01a24ae3-f05e-756a-80e5-57fccda8ed29",
            "auth": {
                "token_url": "http://keycloak:8080/realms/ternakdata/protocol/openid-connect/token",
                "client_id": "ternakdata",
                "client_secret": "client-secret",
                "scope": "openid",
            },
        },
        "storage": {
            "endpoint": "http://rustfs:9000",
            "access_key": "key",
            "secret_key": "s3-secret",
        },
    }
    data.update(changes)
    return data


def test_a_complete_spec_is_valid() -> None:
    run = RunSpec.model_validate(spec())

    assert run.source.port == 5432
    assert run.source.sslmode == "prefer"
    assert run.source.db_schema == "public"
    # Secrets do not show when the spec is printed or logged.
    assert PASSWORD not in repr(run)


def test_a_full_refresh_starts_the_tables_over() -> None:
    assert _refresh(RunSpec.model_validate(spec())) == {}
    assert _refresh(RunSpec.model_validate(spec(full_refresh=True))) == {"refresh": "drop_data"}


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
        RunSpec.model_validate(spec(tables=[table]))


def test_a_table_is_listed_once() -> None:
    table = {"name": "orders", "mode": "replace"}

    with pytest.raises(ValidationError, match="once"):
        RunSpec.model_validate(spec(tables=[table, table]))


def test_unknown_fields_are_refused() -> None:
    with pytest.raises(ValidationError, match="extra"):
        RunSpec.model_validate(spec(extra="x"))


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        (TableSpec(name="t", mode="replace"), {"write_disposition": "replace"}),
        (TableSpec(name="t", mode="append"), {"write_disposition": "append"}),
        (
            TableSpec(name="t", mode="merge", primary_key=["id"], cursor="updated_at"),
            {
                "primary_key": ["id"],
                "write_disposition": {"disposition": "merge", "strategy": "upsert"},
            },
        ),
    ],
)
def test_hints(table: TableSpec, expected: dict[str, Any]) -> None:
    hints = _hints(table)
    cursor = hints.pop("incremental", None)

    assert hints == expected
    assert (cursor.cursor_path if cursor else None) == table.cursor


def test_the_password_is_escaped_in_the_url() -> None:
    url = _postgres_url(RunSpec.model_validate(spec()).source)

    assert url.password == PASSWORD
    assert url.render_as_string(hide_password=False).startswith(
        "postgresql+psycopg://reader:p%40ss%3Aw%2Frd%3F%23@db.example.com:5432/shop"
    )
    assert url.query["sslmode"] == "prefer"
    assert url.query["connect_timeout"] == "10"


def test_errors_show_the_inner_cause_without_secrets() -> None:
    run = RunSpec.model_validate(spec())
    try:
        try:
            raise ConnectionError(f"password {PASSWORD} rejected for client-secret\nstack...")
        except ConnectionError as inner:
            raise RuntimeError("Pipeline step load failed") from inner
    except RuntimeError as outer:
        message = _safe_message(outer, run)

    assert message == "ConnectionError: password *** rejected for ***"


def run_cli(stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ingest_runner"],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_an_invalid_spec_exits_with_2_and_says_where() -> None:
    bad = spec()
    bad["source"]["port"] = 0

    done = run_cli(json.dumps(bad))

    assert done.returncode == 2
    result = json.loads(done.stdout)
    assert result == {"status": "failed", "tables": [], "error": "Invalid run spec: source.port"}
    assert PASSWORD not in done.stdout + done.stderr


def test_a_run_that_fails_exits_with_1() -> None:
    # Nothing listens on port 9 (discard): the source cannot be reached.
    unreachable = spec()
    unreachable["source"] |= {"host": "127.0.0.1", "port": 9, "sslmode": "disable"}

    done = run_cli(json.dumps(unreachable))

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert "connection" in result["error"].lower()
    assert PASSWORD not in done.stdout + done.stderr
