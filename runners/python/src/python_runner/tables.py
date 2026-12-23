"""How a notebook shows rows: a SQL cell's result, and a pandas or Spark DataFrame that is
displayed. Beside the HTML that Jupyter shows, the output holds the columns with their Spark
types and the rows as data, in a media type of its own, for the console's data grid.

The kernel loads this module as it starts (python_runner.notebook), before the code asks for
pandas or Spark: it imports them only once there is a DataFrame to show.
"""

import base64
import datetime as dt
import json
import math
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

# {"columns": [{"name", "type"}], "rows": [[value]], "truncated": bool}
MEDIA_TYPE = "application/vnd.ternakdata.table+json"
# The most rows a table shows.
MAX_ROWS = 1000
# About the most a table takes of the 20 MB a run keeps: with long values, it shows fewer rows.
MAX_BYTES = 2 * 1024 * 1024
# A value of a row is a line of the notebook's JSON, indented this much more than on its own.
INDENT = 9
# The largest integer a browser reads from JSON without rounding it.
MAX_SAFE_INTEGER = 2**53 - 1
# Arrow's unsigned integers, which Spark has not, as the types that hold them.
UNSIGNED = {
    "uint8": "smallint",
    "uint16": "int",
    "uint32": "bigint",
    "uint64": "decimal(20,0)",
}


def register(shell: Any) -> None:
    """Has the kernel show pandas and Spark DataFrames as tables. By name, as neither is
    imported yet; pandas gave its class a new one in version 3."""
    formatter = shell.display_formatter.mimebundle_formatter
    formatter.for_type_by_name("pandas", "DataFrame", pandas_bundle)
    formatter.for_type_by_name("pandas.core.frame", "DataFrame", pandas_bundle)
    formatter.for_type_by_name("pyspark.sql.dataframe", "DataFrame", _displayed_spark)


def pandas_bundle(frame: pd.DataFrame) -> dict[str, Any]:
    """The table of a pandas DataFrame, which brings its own HTML and text."""
    shown = frame.iloc[:MAX_ROWS]
    names: list[str] = []
    types: list[str] = []
    values: list[list[Any]] = []
    for name, column in [*_index_columns(shown), *_columns(shown)]:
        type_, encoded = _pandas_values(column)
        names.append(name)
        types.append(type_)
        values.append(encoded)
    return _bundle(names, types, values, len(shown), more=len(frame) > MAX_ROWS)


def _displayed_spark(frame: Any) -> dict[str, Any] | None:
    # A stream cannot be read this way: it shows as Spark prints it, with its columns.
    return None if frame.isStreaming else spark_bundle(frame)


def spark_bundle(frame: Any) -> dict[str, Any]:
    """The table of a Spark DataFrame's first rows, which runs its query, with their HTML and
    text."""
    fields = frame.schema.fields
    # One row more than it shows, to know whether there are more.
    table = frame.limit(MAX_ROWS + 1).toArrow()
    shown = table.slice(0, MAX_ROWS)
    bundle = _bundle(
        [field.name for field in fields],
        [field.dataType.simpleString() for field in fields],
        # By position: a query may return two columns with the same name.
        [[_json(v) for v in shown.column(i).to_pylist()] for i in range(shown.num_columns)],
        shown.num_rows,
        more=table.num_rows > MAX_ROWS,
    )
    as_pandas = shown.to_pandas()
    return bundle | {"text/html": as_pandas._repr_html_(), "text/plain": repr(as_pandas)}


def _bundle(
    names: list[str], types: list[str], values: list[list[Any]], count: int, *, more: bool
) -> dict[str, Any]:
    """The table, or nothing when not even its first row fits: then its HTML shows."""
    rows: list[list[Any]] = []
    size = 0
    for index in range(count):
        row = [column[index] for column in values]
        text = json.dumps(row, indent=1, ensure_ascii=False)
        size += len(text.encode("utf-8", "replace")) + INDENT * text.count("\n")
        if size > MAX_BYTES:
            if not rows:
                return {}
            more = True
            break
        rows.append(row)
    columns = [{"name": name, "type": type_} for name, type_ in zip(names, types, strict=True)]
    return {MEDIA_TYPE: {"columns": columns, "rows": rows, "truncated": more}}


def _columns(frame: pd.DataFrame) -> list[tuple[str, Any]]:
    # By position: two columns may have the same name.
    return [(_name(name), frame.iloc[:, i]) for i, name in enumerate(frame.columns)]


def _index_columns(frame: pd.DataFrame) -> list[tuple[str, Any]]:
    """The index as columns, named as reset_index() does, such as the keys of a groupby. Not
    an index without a name that only numbers the rows."""
    from pandas.api.types import is_integer_dtype

    index = frame.index
    if index.nlevels == 1:
        if index.name is None and is_integer_dtype(index.dtype):
            return []
        return [("index" if index.name is None else _name(index.name), index)]
    return [
        (f"level_{level}" if name is None else _name(name), index.get_level_values(level))
        for level, name in enumerate(index.names)
    ]


def _name(name: Any) -> str:
    """A column's name; of a column with several levels, such as (amount, sum), amount.sum."""
    if isinstance(name, tuple):
        return ".".join(str(part) for part in name if str(part))
    return str(name)


def _pandas_values(column: Any) -> tuple[str, list[Any]]:
    """The Spark type of a pandas column or index, and its values. As text when Spark has no
    type for it, such as a column with values of several types."""
    import pandas as pd
    import pyarrow as pa
    from pyspark.errors import PySparkTypeError

    try:
        # Not from_pandas, which makes NaN null: a NaN shows as one, as in pandas.
        array = pa.array(column, from_pandas=False)
        if pa.types.is_dictionary(array.type):
            array = array.cast(array.type.value_type)
        return _spark_type(array.type), [_json(value) for value in array.to_pylist()]
    except pa.ArrowException, PySparkTypeError, OverflowError, TypeError, ValueError:
        return "string", [
            None if pd.api.types.is_scalar(value) and pd.isna(value) else str(value)
            for value in column
        ]


def _spark_type(type_: pa.DataType) -> str:
    from pyspark.sql.pandas.types import from_arrow_type

    return UNSIGNED.get(str(type_)) or from_arrow_type(type_).simpleString()


def _json(value: Any) -> Any:
    """A value from Arrow as JSON can hold it, as the control plane gives the rows of a query
    (control_plane/spark/engine.py), except that a large integer is text, so that no browser
    rounds it."""
    match value:
        case None | bool() | str():
            return value
        case int():
            return value if abs(value) <= MAX_SAFE_INTEGER else str(value)
        case float():
            # JSON has no NaN or infinity.
            return value if math.isfinite(value) else str(value)
        case dt.datetime() | dt.date() | dt.time():
            return value.isoformat()
        case dt.timedelta():
            # ISO 8601, in seconds: P2D is PT172800S.
            seconds = value.total_seconds()
            return f"PT{int(seconds) if seconds.is_integer() else seconds}S"
        case bytes():
            return base64.b64encode(value).decode()
        case dict():
            return {str(key): _json(item) for key, item in value.items()}
        case list() | tuple():
            # Arrow gives a map as a list of (key, value) tuples.
            return [_json(item) for item in value]
        case _:
            # A decimal, whole.
            return str(value)
