import datetime as dt
import json
from decimal import Decimal
from typing import Any

import numpy as np
import pandas as pd
import pyarrow as pa
import pytest
from pyspark.sql.types import (
    BinaryType,
    DataType,
    DecimalType,
    DoubleType,
    IntegerType,
    LongType,
    MapType,
    StringType,
    StructField,
    StructType,
    TimestampType,
)
from python_runner import tables
from python_runner.tables import MEDIA_TYPE, pandas_bundle, spark_bundle


class SparkFrame:
    """Stands in for a Spark DataFrame: its schema, and its rows as Arrow gives them."""

    def __init__(self, types: list[DataType], rows: pa.Table) -> None:
        names = rows.column_names
        self.schema = StructType(
            [StructField(name, type_) for name, type_ in zip(names, types, strict=True)]
        )
        self.types = types
        self.rows = rows

    def limit(self, count: int) -> SparkFrame:
        return SparkFrame(self.types, self.rows.slice(0, count))

    def toArrow(self) -> pa.Table:
        return self.rows


def pandas_table(frame: pd.DataFrame) -> dict[str, Any]:
    table = pandas_bundle(frame)[MEDIA_TYPE]
    # As the notebook holds it: no NaN, nor anything else JSON has not.
    json.dumps(table, allow_nan=False)
    return table


def types(table: dict[str, Any]) -> dict[str, str]:
    return {column["name"]: column["type"] for column in table["columns"]}


def test_a_pandas_dataframe_gives_its_columns_with_spark_types() -> None:
    table = pandas_table(
        pd.DataFrame(
            {
                "orders": [42, 17],
                "share": [0.5, np.nan],
                "band": ["small", None],
                "amount": [Decimal("5120.40"), None],
                "day": [dt.date(2026, 12, 19), None],
                "at": pd.to_datetime(["2026-12-19T07:00:00", None]),
                "paid": pd.array([True, None], dtype="boolean"),
                "kind": pd.Categorical(["a", "b"]),
                "count": np.array([1, 2], dtype="uint32"),
                "took": pd.to_timedelta(["2 days", None]),
                "items": [["feed"], None],
            }
        )
    )

    assert types(table) == {
        "orders": "bigint",
        "share": "double",
        "band": "string",
        "amount": "decimal(6,2)",
        "day": "date",
        "at": "timestamp",
        "paid": "boolean",
        "kind": "string",
        "count": "bigint",
        "took": "interval day to second",
        "items": "array<string>",
    }
    assert table["rows"] == [
        [42, 0.5, "small", "5120.40", "2026-12-19", "2026-12-19T07:00:00", True, "a", 1]
        + ["PT172800S", ["feed"]],
        [17, "nan", None, None, None, None, None, "b", 2, None, None],
    ]
    assert table["truncated"] is False


def test_an_integer_a_browser_would_round_is_text() -> None:
    table = pandas_table(pd.DataFrame({"id": [2**53 - 1, 2**53 + 1]}))

    assert table["rows"] == [[2**53 - 1], [str(2**53 + 1)]]


def test_a_pandas_column_spark_has_no_type_for_is_text() -> None:
    table = pandas_table(
        pd.DataFrame(
            {
                "mixed": [1, "a", None],
                "huge": [2**70, 1, None],
                "month": pd.period_range("2026-01", periods=3, freq="M"),
            }
        )
    )

    assert set(types(table).values()) == {"string"}
    assert table["rows"] == [
        ["1", str(2**70), "2026-01"],
        ["a", "1", "2026-02"],
        [None, None, "2026-03"],
    ]


def test_the_index_shows_when_it_says_something() -> None:
    frame = pd.DataFrame({"band": ["small", "large"], "barn": ["N", "S"], "orders": [2, 1]})

    by_band = pandas_table(frame.groupby("band")[["orders"]].sum())
    by_both = pandas_table(frame.set_index(["band", "barn"]))
    described = pandas_table(frame.describe())
    filtered = pandas_table(frame[frame.orders == 1])

    assert list(types(by_band)) == ["band", "orders"]
    assert list(types(by_both)) == ["band", "barn", "orders"]
    assert described["columns"][0] == {"name": "index", "type": "string"}
    assert described["rows"][0] == ["count", 2.0]
    # Only the numbers of the rows kept.
    assert list(types(filtered)) == ["band", "barn", "orders"]


def test_columns_with_the_same_name_or_several_levels_each_show() -> None:
    twice = pandas_table(pd.DataFrame([[1, "a"]], columns=["x", "x"]))
    levels = pandas_table(
        pd.DataFrame([[1, 2]], columns=pd.MultiIndex.from_tuples([("amount", "sum"), ("n", "")]))
    )

    assert twice["columns"] == [{"name": "x", "type": "bigint"}, {"name": "x", "type": "string"}]
    assert twice["rows"] == [[1, "a"]]
    assert list(types(levels)) == ["amount.sum", "n"]


@pytest.mark.parametrize(("count", "more"), [(0, False), (1000, False), (1001, True)])
def test_a_table_shows_at_most_1000_rows(count: int, more: bool) -> None:
    of_pandas = pandas_table(pd.DataFrame({"n": range(count)}))
    rows = pa.table({"n": pa.array(range(count), pa.int64())})
    of_spark = spark_bundle(SparkFrame([LongType()], rows))[MEDIA_TYPE]

    for table in (of_pandas, of_spark):
        assert table["columns"] == [{"name": "n", "type": "bigint"}]
        assert len(table["rows"]) == min(count, 1000)
        assert table["truncated"] is more


def test_long_values_leave_fewer_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tables, "MAX_BYTES", 1000)

    table = pandas_table(pd.DataFrame({"note": ["x" * 300] * 10}))

    assert len(table["rows"]) == 3
    assert table["truncated"] is True
    # Not even one row: the DataFrame's own HTML shows instead.
    assert pandas_bundle(pd.DataFrame({"note": ["x" * 2000]})) == {}


def test_a_spark_dataframe_gives_its_rows_as_the_sql_editor_shows_them() -> None:
    given: list[DataType] = [
        LongType(),
        DecimalType(12, 2),
        DoubleType(),
        TimestampType(),
        BinaryType(),
        MapType(StringType(), IntegerType()),
        StructType([StructField("a", IntegerType())]),
        LongType(),
    ]
    at = dt.datetime(2026, 12, 19, 7, tzinfo=dt.UTC)
    columns = [
        pa.array([1, 2**60]),
        pa.array([Decimal("1.50"), None], pa.decimal128(12, 2)),
        pa.array([float("nan"), float("inf")], from_pandas=False),
        pa.array([at, None], pa.timestamp("us", tz="UTC")),
        pa.array([b"ab", None]),
        pa.array([[("k", 1)], None], pa.map_(pa.string(), pa.int32())),
        pa.array([{"a": 1}, None]),
        pa.array([3, 4]),
    ]
    rows = pa.Table.from_arrays(columns, names=[*"abcdefg", "a"])

    bundle = spark_bundle(SparkFrame(given, rows))

    table = bundle[MEDIA_TYPE]
    assert [column["type"] for column in table["columns"]] == [
        "bigint",
        "decimal(12,2)",
        "double",
        "timestamp",
        "binary",
        "map<string,int>",
        "struct<a:int>",
        "bigint",
    ]
    assert table["rows"] == [
        [1, "1.50", "nan", "2026-12-19T07:00:00+00:00", "YWI=", [["k", 1]], {"a": 1}, 3],
        [str(2**60), None, "inf", None, None, None, None, 4],
    ]
    # Jupyter shows a downloaded notebook's tables from these.
    assert "<table" in bundle["text/html"]
    assert "1.50" in bundle["text/plain"]
