from types import SimpleNamespace
from typing import Any

import pytest

from dbt_runner.spec import RunSpec
from dbt_runner.transform import (
    node_result,
    profiles,
    session_conf,
    token_setting,
)


def test_session_conf_has_every_catalog_and_the_default_namespace(spec: dict[str, Any]) -> None:
    run = RunSpec.model_validate(spec)

    conf = session_conf(run.spark, run.auth)

    assert conf["spark.sql.defaultCatalog"] == "lab"
    assert conf["spark.sql.catalog.lab.default-namespace"] == "analytics"
    for catalog in spec["spark"]["catalogs"]:
        name = catalog["name"]
        prefix = f"spark.sql.catalog.{name}"
        assert conf[prefix] == "org.apache.iceberg.spark.SparkCatalog"
        assert conf[f"{prefix}.type"] == "rest"
        assert conf[f"{prefix}.warehouse"].endswith(f"/{name}")
        assert conf[f"{prefix}.header.X-Iceberg-Access-Delegation"] == "remote-signing"
        # Lakekeeper purges a dropped table: Spark could no longer read it to find its files.
        assert conf[f"{prefix}.rest-catalog-purge"] == "true"
        # The run token, and where Spark exchanges it for a new one.
        assert conf[token_setting(name)] == spec["auth"]["token"]
        assert conf[f"{prefix}.oauth2-server-uri"] == spec["auth"]["exchange_url"]
    # No secret to get tokens with: Spark only renews the ones it was given.
    assert not [key for key in conf if key.endswith((".credential", ".scope"))]
    # Volumes, through the volume signer, with the token the settings have at the time.
    assert conf["spark.ternakdata.volume-signer.uri"] == spec["spark"]["volume_signer_uri"]
    assert conf["fs.volume.impl.disable.cache"] == "true"


def test_profiles_use_the_runner_session(spec: dict[str, Any]) -> None:
    output = profiles(RunSpec.model_validate(spec), "sc://127.0.0.1:15002")["ternakdata"][
        "outputs"
    ]["run"]

    assert output["method"] == "session"
    assert output["host"] == "sc://127.0.0.1:15002"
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


def test_a_table_that_is_not_found_may_be_one_without_access() -> None:
    message = (
        "Runtime Error in model sales\n  [TABLE_OR_VIEW_NOT_FOUND] The table or view "
        "`lab`.`ops`.`pay` cannot be found."
    )

    result = node_result(node(status="error", message=message), "lab")

    assert result.message == (
        "Runtime Error in model sales [TABLE_OR_VIEW_NOT_FOUND] The table or view "
        "`lab`.`ops`.`pay` not found, or the run's service account has no access."
    )


def test_messages_are_one_short_line() -> None:
    message = "Database Error\n  in model fct_sales\n" + "x" * 1000

    result = node_result(node(status="error", message=message), "lab")

    assert result.message is not None
    assert result.message.startswith("Database Error in model fct_sales x")
    assert len(result.message) == 500
