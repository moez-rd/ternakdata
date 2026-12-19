"""The parts of the Spark adapter that need no Spark server."""

import datetime as dt
import uuid
from decimal import Decimal

import pytest

from control_plane.ports import QueryCatalog
from control_plane.spark.engine import VOLUME_SIGNER_URI, SparkConnectEngine, _json

PROJECT = uuid.UUID("01a24a9e-6ded-7529-9ec5-3b32d7c58cf1")
CATALOG = QueryCatalog("prod", PROJECT, uuid.uuid7())


def engine() -> SparkConnectEngine:
    return SparkConnectEngine(
        "sc://spark:15002",
        "http://lakekeeper:8181/catalog",
        "http://control-plane:8000/volume-signer",
        timeout=60,
        catalog_token=lambda catalog_id, valid_for: f"{catalog_id}-for-{valid_for:g}s",
    )


def test_session_has_only_the_given_catalogs() -> None:
    conf = engine()._session_conf([CATALOG])

    assert conf["spark.sql.catalog.prod"] == "org.apache.iceberg.spark.SparkCatalog"
    assert conf["spark.sql.catalog.prod.uri"] == "http://lakekeeper:8181/catalog"
    assert conf["spark.sql.catalog.prod.warehouse"] == f"{PROJECT}/prod"
    assert conf["spark.sql.variable.substitute"] == "false"
    catalogs = {key.split(".")[3] for key in conf if key.startswith("spark.sql.catalog.")}
    assert catalogs == {"prod"}


def test_session_reads_volumes_through_the_volume_signer_only() -> None:
    conf = engine()._session_conf([CATALOG])

    assert conf[VOLUME_SIGNER_URI] == "http://control-plane:8000/volume-signer"
    # Files by path: check_query lets through `volume://` paths only.
    assert conf["spark.sql.runSQLOnFiles"] == "true"
    # Each session its own file system, holding its own tokens.
    assert conf["fs.volume.impl.disable.cache"] == "true"


def test_each_catalog_gets_its_own_token_that_outlasts_the_query() -> None:
    other = QueryCatalog("lab", PROJECT, uuid.uuid7())

    conf = engine()._session_conf([CATALOG, other])

    for catalog in (CATALOG, other):
        name = catalog.name
        assert conf[f"spark.sql.catalog.{name}.token"] == f"{catalog.catalog_id}-for-90s"
        assert conf[f"spark.sql.catalog.{name}.token-refresh-enabled"] == "false"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, True),
        (2**63 - 1, 2**63 - 1),
        (1.5, 1.5),
        (float("nan"), "nan"),
        (float("-inf"), "-inf"),
        (Decimal("15000.10"), "15000.10"),
        (dt.datetime(2026, 12, 1, 8, 0, tzinfo=dt.UTC), "2026-12-01T08:00:00+00:00"),
        (dt.date(2026, 12, 1), "2026-12-01"),
        (dt.timedelta(days=2), "PT172800S"),
        (dt.timedelta(seconds=1.5), "PT1.5S"),
        (b"hi", "aGk="),
        ([Decimal("1.0"), None], ["1.0", None]),
        ({"x": Decimal("2")}, {"x": "2"}),
        ([("k", 1)], [["k", 1]]),
    ],
)
def test_values_become_json(value: object, expected: object) -> None:
    assert _json(value) == expected
