import socket
import time
from types import SimpleNamespace
from typing import Any

import pytest

from dbt_runner.spec import RunSpec
from dbt_runner.transform import (
    DbtFailed,
    check_reachable,
    node_result,
    profiles,
    session_conf,
    token_setting,
)


def test_session_conf_has_every_catalog(spec: dict[str, Any]) -> None:
    conf = session_conf(RunSpec.model_validate(spec).spark)

    assert conf["spark.sql.defaultCatalog"] == "lab"
    for catalog in spec["spark"]["catalogs"]:
        name = catalog["name"]
        prefix = f"spark.sql.catalog.{name}"
        assert conf[prefix] == "org.apache.iceberg.spark.SparkCatalog"
        assert conf[f"{prefix}.type"] == "rest"
        assert conf[f"{prefix}.warehouse"].endswith(f"/{name}")
        assert conf[f"{prefix}.header.X-Iceberg-Access-Delegation"] == "remote-signing"
        # The run token, and where Spark exchanges it for a new one.
        assert conf[token_setting(name)] == catalog["auth"]["token"]
        assert conf[f"{prefix}.oauth2-server-uri"] == catalog["auth"]["exchange_url"]
    # No secret to get tokens with: Spark only renews the ones it was given.
    assert not [key for key in conf if key.endswith((".credential", ".scope"))]


def test_profiles_use_the_runner_session(spec: dict[str, Any]) -> None:
    output = profiles(RunSpec.model_validate(spec))["ternakdata"]["outputs"]["run"]

    assert output["method"] == "session"
    assert output["schema"] == "analytics"
    assert output["threads"] == 1


def node(
    kind: str = "model", status: str = "success", schema: str = "shop_mart", **more: Any
) -> SimpleNamespace:
    """A stand-in for one of dbt's run results."""
    config = SimpleNamespace(materialized=more.pop("materialized", "table"))
    dbt_node = SimpleNamespace(
        name="fct_sales",
        alias=more.pop("alias", None),
        schema=schema,
        resource_type=SimpleNamespace(value=kind),
        config=config,
    )
    return SimpleNamespace(
        node=dbt_node,
        status=SimpleNamespace(value=status),
        execution_time=more.pop("execution_time", 0.12345),
        message=more.pop("message", "OK"),
    )


def test_a_model_names_the_table_it_wrote() -> None:
    result = node_result(node(), "lab")

    assert result.status == "success"
    assert result.seconds == 0.123
    assert result.relation == "lab.shop_mart.fct_sales"
    # dbt's message for a node that succeeded says nothing useful.
    assert result.message is None


def test_a_schema_with_a_catalog_keeps_it() -> None:
    assert node_result(node(schema="prod.shop", alias="sales"), "lab").relation == "prod.shop.sales"


@pytest.mark.parametrize(
    ("kind", "materialized"), [("test", "test"), ("model", "ephemeral"), ("operation", None)]
)
def test_nodes_that_write_nothing_have_no_relation(kind: str, materialized: str | None) -> None:
    assert node_result(node(kind=kind, materialized=materialized), "lab").relation is None


@pytest.mark.parametrize(
    ("raw", "status"),
    [
        ("pass", "success"),
        ("warn", "warn"),
        ("skipped", "skipped"),
        ("fail", "error"),
        ("error", "error"),
        ("runtime error", "error"),
    ],
)
def test_statuses(raw: str, status: str) -> None:
    assert node_result(node(status=raw), "lab").status == status


def test_messages_are_one_short_line() -> None:
    message = "Database Error\n  in model fct_sales\n" + "x" * 1000

    result = node_result(node(status="error", message=message), "lab")

    assert result.message is not None
    assert result.message.startswith("Database Error in model fct_sales x")
    assert len(result.message) == 500


def test_a_listening_spark_connect_server_is_reachable() -> None:
    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        check_reachable(f"sc://127.0.0.1:{port}/;user_id=dbt")


def test_an_unreachable_spark_connect_server_fails_at_once(closed_port: int) -> None:
    started = time.monotonic()

    with pytest.raises(DbtFailed, match=f"Spark Connect at 127.0.0.1:{closed_port} cannot be"):
        check_reachable(f"sc://127.0.0.1:{closed_port}", timeout=5)
    assert time.monotonic() - started < 6
