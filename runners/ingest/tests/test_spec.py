import json
import subprocess
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from ingest_runner.ingest import (
    PrivateAddressError,
    _hints,
    _postgres_url,
    _refresh,
    _resource,
    _rest_api_source,
    check_public,
    guarded_session,
)
from ingest_runner.main import _safe_message
from ingest_runner.spec import PostgresSource, RestApiSource, RestResource, RunSpec, TableSpec

PASSWORD = "p@ss:w/rd?#"


def spec(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ingestion": "p_01a24b26",
        "source": {
            "kind": "postgres",
            "host": "db.example.com",
            "database": "shop",
            "user": "reader",
            "password": PASSWORD,
            "tables": [
                {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"}
            ],
        },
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


def postgres_spec(**changes: Any) -> dict[str, Any]:
    data = spec()
    data["source"] |= changes
    return data


TOKEN = "api-token-123"


def rest_spec(**changes: Any) -> dict[str, Any]:
    source: dict[str, Any] = {
        "kind": "rest_api",
        "base_url": "https://api.example.com/v1",
        "auth": {"type": "bearer"},
        "secret": TOKEN,
        "resources": [
            {
                "name": "orders",
                "path": "orders",
                "mode": "merge",
                "primary_key": ["id"],
                "cursor": {
                    "field": "updated_at",
                    "param": "updated_since",
                    "initial_value": "2026-01-01T00:00:00Z",
                },
            },
            {"name": "order_items", "path": "orders/{orders.id}/items", "mode": "append"},
        ],
    }
    return spec(source=source | changes)


def postgres(run: RunSpec) -> PostgresSource:
    assert isinstance(run.source, PostgresSource)
    return run.source


def rest(run: RunSpec) -> RestApiSource:
    assert isinstance(run.source, RestApiSource)
    return run.source


def test_a_complete_spec_is_valid() -> None:
    run = RunSpec.model_validate(spec())
    source = postgres(run)

    assert source.port == 5432
    assert source.sslmode == "prefer"
    assert source.db_schema == "public"
    assert run.names == ["orders"]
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
        RunSpec.model_validate(postgres_spec(tables=[table]))


def test_a_table_is_listed_once() -> None:
    table = {"name": "orders", "mode": "replace"}

    with pytest.raises(ValidationError, match="once"):
        RunSpec.model_validate(postgres_spec(tables=[table, table]))


def test_select_picks_some_of_the_tables() -> None:
    tables = [{"name": "orders", "mode": "replace"}, {"name": "customers", "mode": "replace"}]

    run = RunSpec.model_validate(postgres_spec(tables=tables) | {"select": ["customers"]})

    assert run.names == ["customers"]
    with pytest.raises(ValidationError, match="does not have"):
        RunSpec.model_validate(postgres_spec(tables=tables) | {"select": ["missing"]})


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
    url = _postgres_url(postgres(RunSpec.model_validate(spec())))

    assert url.password == PASSWORD
    assert url.render_as_string(hide_password=False).startswith(
        "postgresql+psycopg://reader:p%40ss%3Aw%2Frd%3F%23@db.example.com:5432/shop"
    )
    assert url.query["sslmode"] == "prefer"
    assert url.query["connect_timeout"] == "10"


def test_a_rest_api_spec_is_valid() -> None:
    run = RunSpec.model_validate(rest_spec())
    source = rest(run)

    assert run.names == ["orders", "order_items"]
    assert source.resources[1].parent == ("orders", "id")
    assert source.resources[0].max_nesting == 1
    assert TOKEN not in repr(run)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"secret": None}, "bearer needs a secret"),
        ({"auth": {"type": "api_key", "name": "k", "location": "body"}}, "location"),
    ],
)
def test_invalid_rest_api_sources(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        RunSpec.model_validate(rest_spec(**changes))


@pytest.mark.parametrize(
    ("resources", "message"),
    [
        ([{"name": "a", "path": "a", "mode": "merge"}], "merge needs a primary_key"),
        (
            [
                {
                    "name": "a",
                    "path": "a",
                    "mode": "replace",
                    "cursor": {"field": "u", "param": "since", "initial_value": "0"},
                }
            ],
            "replace takes no cursor",
        ),
        ([{"name": "a", "path": "a/{b.id}/{c.id}", "mode": "append"}], "one {resource.field}"),
        ([{"name": "a", "path": "a/{id}", "mode": "append"}], "one {resource.field}"),
        ([{"name": "a", "path": "a/{b.id}", "mode": "append"}], "not a top-level"),
        ([{"name": "a", "path": "a/{a.id}", "mode": "append"}], "not a top-level"),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {"name": "b", "path": "a/{a.id}", "mode": "append"},
                {"name": "c", "path": "b/{b.id}", "mode": "append"},
            ],
            "not a top-level",
        ),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {
                    "name": "b",
                    "path": "a/{a.id}",
                    "mode": "append",
                    "cursor": {"field": "u", "param": "since", "initial_value": "0"},
                },
            ],
            "child resource takes no cursor",
        ),
        (
            [
                {"name": "a", "path": "a", "mode": "append"},
                {"name": "a", "path": "b", "mode": "append"},
            ],
            "once",
        ),
        ([{"name": "a", "path": "a", "mode": "append", "max_nesting": 4}], "max_nesting"),
    ],
)
def test_invalid_resources(resources: list[dict[str, Any]], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        RunSpec.model_validate(rest_spec(resources=resources))


def test_a_resource_as_dlt_takes_it() -> None:
    orders, items = rest(RunSpec.model_validate(rest_spec())).resources

    assert _resource(orders) == {
        "name": "orders",
        "endpoint": {
            "path": "orders",
            "params": {
                "updated_since": {
                    "type": "incremental",
                    "cursor_path": "updated_at",
                    "initial_value": "2026-01-01T00:00:00Z",
                }
            },
            "paginator": "auto",
        },
        "write_disposition": {"disposition": "merge", "strategy": "upsert"},
        "max_table_nesting": 1,
        "primary_key": ["id"],
    }
    assert _resource(items)["endpoint"]["path"] == "orders/{resources.orders.id}/items"
    assert _resource(items)["include_from_parent"] == ["id"]


def test_paginators_and_selectors_reach_dlt() -> None:
    resource = RestResource.model_validate(
        {
            "name": "users",
            "path": "users",
            "params": {"status": "active"},
            "data_selector": "data.items",
            "mode": "replace",
            "paginator": {
                "type": "offset",
                "limit": 50,
                "offset_param": "skip",
                "limit_param": "take",
                "total_path": None,
            },
        }
    )

    endpoint = _resource(resource)["endpoint"]

    assert endpoint["params"] == {"status": "active"}
    assert endpoint["data_selector"] == "data.items"
    assert endpoint["paginator"] == {
        "type": "offset",
        "limit": 50,
        "offset_param": "skip",
        "limit_param": "take",
        "total_path": None,
    }


@pytest.mark.parametrize(
    "auth",
    [
        {"type": "bearer"},
        {"type": "api_key", "name": "X-API-Key", "location": "header"},
        {"type": "basic", "username": "me"},
        {
            "type": "oauth2_client_credentials",
            "token_url": "https://id.example.com/token",
            "client_id": "c",
        },
    ],
)
def test_dlt_builds_the_rest_api_source(auth: dict[str, Any]) -> None:
    # Builds the dlt source without calling the API: the config is one dlt accepts.
    source = _rest_api_source(rest(RunSpec.model_validate(rest_spec(auth=auth))))

    assert set(source.resources) == {"orders", "order_items"}


@pytest.mark.parametrize("host", ["127.0.0.1", "10.1.2.3", "169.254.169.254", "::1", "localhost"])
def test_private_addresses_are_refused(host: str) -> None:
    with pytest.raises(PrivateAddressError, match="private address"):
        check_public(host)


def test_public_addresses_pass() -> None:
    check_public("8.8.8.8")


def test_the_session_checks_every_request() -> None:
    # Nothing is sent: the check refuses before the request leaves.
    with pytest.raises(PrivateAddressError):
        guarded_session(allow_private=False).get("http://127.0.0.1:9/next-page")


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
    done = run_cli(json.dumps(postgres_spec(port=0)))

    assert done.returncode == 2
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert result["error"].startswith("Invalid run spec: source.postgres.port")
    assert PASSWORD not in done.stdout + done.stderr


def test_a_run_that_fails_exits_with_1() -> None:
    # Nothing listens on port 9 (discard): the source cannot be reached.
    unreachable = postgres_spec(host="127.0.0.1", port=9, sslmode="disable")

    done = run_cli(json.dumps(unreachable))

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert "connection" in result["error"].lower()
    assert PASSWORD not in done.stdout + done.stderr
