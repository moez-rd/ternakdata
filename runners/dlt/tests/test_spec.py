import json
import subprocess
import sys
from typing import Any

import pytest
from pydantic import ValidationError

from dlt_runner.ingest import catalog_config, refresh
from dlt_runner.main import safe_message
from dlt_runner.spec import RunSpec, TableTarget, parse_spec
from ternakdata_connectors.postgres.models import PostgresSettings, PostgresSource
from ternakdata_connectors.rest_api.models import RestApiSource

PASSWORD = "p@ss:w/rd?#"
TOKEN = "api-token-123"
RUN_TOKEN = "run-token-456"


def spec(**changes: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ingestion": "p_01a24b26",
        "kind": "postgres",
        "settings": {"host": "db.example.com", "database": "shop", "user": "reader"},
        "secret": PASSWORD,
        "source": {
            "tables": [
                {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"}
            ],
        },
        "target": {
            "kind": "tables",
            "catalog_uri": "http://lakekeeper:8181/catalog",
            "warehouse": "01a24a9e-6ded-7529-9ec5-3b32d7c58cf1/lab",
            "namespace": "shop_raw",
            "bucket": "ternakdata-01a24ae3-f05e-756a-80e5-57fccda8ed29",
            "auth": {
                "token": RUN_TOKEN,
                "exchange_url": "http://control-plane:8000/oauth/token",
            },
            "storage": {
                "endpoint": "http://rustfs:9000",
                "access_key": "key",
                "secret_key": "s3-secret",
                "session_token": "s3-session",
            },
        },
    }
    data.update(changes)
    return data


def rest_spec(**changes: Any) -> dict[str, Any]:
    rest: dict[str, Any] = {
        "kind": "rest_api",
        "settings": {"base_url": "https://api.example.com/v1", "auth": {"type": "bearer"}},
        "secret": TOKEN,
        "source": {
            "resources": [
                {"name": "orders", "path": "orders", "mode": "replace"},
                {"name": "order_items", "path": "orders/{orders.id}/items", "mode": "append"},
            ]
        },
    }
    return spec(**(rest | changes))


def parse(data: dict[str, Any]) -> RunSpec:
    return parse_spec(json.dumps(data))


def test_a_postgres_spec_is_read_by_its_connector() -> None:
    run = parse(spec())

    assert isinstance(run.settings, PostgresSettings)
    assert isinstance(run.source, PostgresSource)
    assert (run.settings.port, run.settings.sslmode, run.source.db_schema) == (
        5432,
        "prefer",
        "public",
    )
    assert run.names == ["orders"]
    # Secrets do not show when the spec is printed or logged.
    assert PASSWORD not in repr(run)


def test_a_rest_api_spec_is_read_by_its_connector() -> None:
    run = parse(rest_spec())

    assert isinstance(run.source, RestApiSource)
    assert run.names == ["orders", "order_items"]
    assert TOKEN not in repr(run)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"kind": "oracle"}, "kind"),
        ({"source": {"resources": [{"name": "a", "path": "a", "mode": "replace"}]}}, "tables"),
        ({"secret": None}, "need a secret"),
        ({"extra": "x"}, "extra"),
    ],
)
def test_invalid_specs(changes: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        parse(spec(**changes))


def test_the_catalog_server_always_needs_a_run_token() -> None:
    data = spec()
    del data["target"]["auth"]

    with pytest.raises(ValidationError, match=r"target\.tables\.auth"):
        parse(data)


def volume_spec(**changes: Any) -> dict[str, Any]:
    data = spec(
        kind="s3",
        settings={"bucket": "shop-files", "access_key_id": "reader"},
        source={"files": [{"name": "invoices", "prefix": "invoices", "glob": "**/*.pdf"}]},
        target={
            "kind": "volume",
            "endpoint": "http://rustfs:9000",
            "bucket": "ternakdata-01a24ae3-f05e-756a-80e5-57fccda8ed29",
            "prefix": "volumes/01a24b26-0000-7000-8000-000000000000/landing/",
            "path": "volume://lab/shop_raw/files/landing/",
            "signer_uri": "http://control-plane:8000/volume-signer",
            "auth": {"token": RUN_TOKEN, "exchange_url": "http://control-plane:8000/oauth/token"},
        },
    )
    data.update(changes)
    return data


def test_files_go_to_a_volume_without_a_storage_key() -> None:
    run = parse(volume_spec())

    assert run.names == ["invoices"]
    assert "storage" not in run.target.model_dump()


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (volume_spec(target=spec()["target"]), "s3 writes files to a volume"),
        (spec(target=volume_spec()["target"]), "postgres writes tables"),
    ],
)
def test_the_target_fits_what_the_connector_reads(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        parse(data)


def test_without_auth_a_rest_api_needs_no_secret() -> None:
    data = rest_spec(secret=None)
    data["settings"]["auth"] = {"type": "none"}

    assert parse(data).secret is None
    with pytest.raises(ValidationError, match="need a secret"):
        parse(rest_spec(secret=None))


def test_the_catalog_signs_in_with_the_renewed_run_token() -> None:
    run = parse(spec())
    assert isinstance(run.target, TableTarget)

    config = catalog_config(run.target)

    assert config["auth"] == {"type": "custom", "impl": "dlt_runner.tokens.RunTokenAuth"}
    # The token itself is never in the config: RunTokenAuth hands out the current one.
    assert RUN_TOKEN not in json.dumps(config)
    assert not {"credential", "token", "oauth2-server-uri"} & set(config)
    assert RUN_TOKEN not in repr(run)


def test_select_picks_some_of_the_tables() -> None:
    tables = [{"name": "orders", "mode": "replace"}, {"name": "customers", "mode": "replace"}]

    run = parse(spec(source={"tables": tables}, select=["customers"]))

    assert run.names == ["customers"]
    with pytest.raises(ValidationError, match="does not have"):
        parse(spec(source={"tables": tables}, select=["missing"]))


def test_a_full_refresh_starts_the_tables_over() -> None:
    assert refresh(parse(spec())) == {}
    assert refresh(parse(spec(full_refresh=True))) == {"refresh": "drop_data"}


# A run token renewed during the run: not in the spec, but a JWT.
RENEWED = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiJjYXRhbG9nIn0.c2lnbmF0dXJl"


def test_errors_show_the_inner_cause_without_secrets() -> None:
    run = parse(spec())
    try:
        try:
            raise ConnectionError(
                f"password {PASSWORD} rejected for {RUN_TOKEN} and {RENEWED}\nstack..."
            )
        except ConnectionError as inner:
            raise RuntimeError("Pipeline step load failed") from inner
    except RuntimeError as outer:
        message = safe_message(outer, run)

    assert message == "ConnectionError: password *** rejected for *** and ***"


def run_cli(stdin: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "dlt_runner"],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_an_invalid_spec_exits_with_2_and_says_where() -> None:
    data = spec()
    data["settings"]["port"] = 0

    done = run_cli(json.dumps(data))

    assert done.returncode == 2
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert result["error"] == "Invalid run spec: postgres.settings.port"
    assert PASSWORD not in done.stdout + done.stderr


def test_a_run_that_fails_exits_with_1() -> None:
    # Nothing listens on port 9 (discard): the source cannot be reached.
    data = spec(settings={"host": "127.0.0.1", "port": 9, "database": "shop", "user": "reader"})
    data["settings"]["sslmode"] = "disable"

    done = run_cli(json.dumps(data))

    assert done.returncode == 1
    result = json.loads(done.stdout)
    assert result["status"] == "failed"
    assert "connection" in result["error"].lower()
    assert PASSWORD not in done.stdout + done.stderr


def test_a_mysql_spec_is_parsed_by_its_connector() -> None:
    data = spec(
        kind="mysql",
        settings={"host": "db.example.com", "database": "shop", "user": "reader"},
        source={"tables": [{"name": "orders", "mode": "replace"}]},
    )

    assert parse(data).kind == "mysql"


SOURCE_VOLUME = {
    "endpoint": "http://rustfs:9000",
    "bucket": "ternakdata-01a24ae3-f05e-756a-80e5-57fccda8ed29",
    "prefix": "volumes/01a24b26-0000-7000-8000-000000000000/",
    "path": "volume://lab/landing/uploads/",
    "signer_uri": "http://control-plane:8000/volume-signer",
    "auth": {"token": "reader-token", "exchange_url": "http://control-plane:8000/oauth/token"},
}


def volume_source_spec(**changes: Any) -> dict[str, Any]:
    data = spec(
        kind="volume",
        settings={},
        secret=None,
        source={"tables": [{"name": "sales", "path": "sales", "format": "csv"}]},
        source_volume=SOURCE_VOLUME,
    )
    data.update(changes)
    return data


def test_a_volume_source_reads_files_into_tables_without_a_connection() -> None:
    run = parse(volume_source_spec())

    assert run.names == ["sales"]
    assert isinstance(run.target, TableTarget)
    assert run.source_volume is not None
    assert run.source_volume.auth.token.get_secret_value() == "reader-token"


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (volume_source_spec(source_volume=None), "a source_volume is for a volume source"),
        (spec(source_volume=SOURCE_VOLUME), "a source_volume is for a volume source"),
        (volume_source_spec(target=volume_spec()["target"]), "volume writes tables"),
        (volume_source_spec(settings={"host": "db"}), "settings"),
    ],
)
def test_only_a_volume_source_has_a_source_volume(data: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        parse(data)
