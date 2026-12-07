"""QueryEngine backed by a Spark Connect server, with Iceberg catalogs on Lakekeeper.

Every run opens its own Spark Connect session and sets up only the catalogs it is
given, so one caller's session never holds another project's catalogs. The Spark
Connect client blocks, so it runs in worker threads.
"""

import base64
import datetime as dt
import math
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any

import anyio
from anyio import to_thread
from pyspark.errors import PySparkException
from pyspark.sql.connect.session import SparkSession

from control_plane.ports import (
    JsonValue,
    QueryArg,
    QueryCatalog,
    QueryEngineError,
    QueryFailedError,
    QueryResult,
    ResultColumn,
)

# Returns a token for the catalog server, valid for at least the given seconds.
# None when the catalog server needs no authentication.
CatalogToken = Callable[[float], Awaitable[str]]


class SparkConnectEngine:
    def __init__(
        self,
        url: str,
        catalog_uri: str,
        timeout: float,
        catalog_token: CatalogToken | None = None,
    ) -> None:
        """`url` is the Spark Connect address (sc://host:port), `catalog_uri` the
        Iceberg REST catalog as the Spark server reaches it."""
        self._url = url
        self._catalog_uri = catalog_uri
        self._timeout = timeout
        self._catalog_token = catalog_token

    async def run(
        self,
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        # The token must outlast the query: Spark sends it with every catalog call,
        # and Lakekeeper checks it again for each file read (remote signing).
        token = await self._catalog_token(self._timeout + 30) if self._catalog_token else None
        conf = self._session_conf(catalogs, token)
        spark = await to_thread.run_sync(self._open, conf)
        try:
            with anyio.fail_after(self._timeout):
                return await to_thread.run_sync(
                    _fetch, spark, sql, max_rows, args, abandon_on_cancel=True
                )
        except TimeoutError:
            await to_thread.run_sync(spark.interruptAll)
            raise QueryFailedError(
                f"The query took longer than {self._timeout:g} seconds and was stopped"
            ) from None
        finally:
            await to_thread.run_sync(spark.stop)

    def _open(self, conf: dict[str, str]) -> SparkSession:
        # A Builder of its own: SparkSession.builder is shared by the whole process.
        try:
            return SparkSession.Builder().remote(self._url).config(map={**conf}).create()
        except Exception as exc:
            raise QueryEngineError(f"Could not reach the query engine: {exc}") from exc

    def _session_conf(self, catalogs: Sequence[QueryCatalog], token: str | None) -> dict[str, str]:
        conf = {
            # Already refused by check_query; set here as well, in the session itself.
            "spark.sql.variable.substitute": "false",
            "spark.sql.runSQLOnFiles": "false",
        }
        for catalog in catalogs:
            prefix = f"spark.sql.catalog.{catalog.name}"
            conf |= {
                prefix: "org.apache.iceberg.spark.SparkCatalog",
                f"{prefix}.type": "rest",
                f"{prefix}.uri": self._catalog_uri,
                # Lakekeeper finds a warehouse by its project and name.
                f"{prefix}.warehouse": f"{catalog.project_id}/{catalog.name}",
                # The object storage has no STS: Lakekeeper signs each file request.
                f"{prefix}.header.X-Iceberg-Access-Delegation": "remote-signing",
            }
            if token is not None:
                # The token lasts the whole run; Iceberg must not try to refresh it.
                conf |= {f"{prefix}.token": token, f"{prefix}.token-refresh-enabled": "false"}
        return conf


def _fetch(
    spark: SparkSession, sql: str, max_rows: int, args: Mapping[str, QueryArg] | None
) -> QueryResult:
    try:
        # Spark binds the named parameters (:name) itself.
        frame = spark.sql(sql, args=dict(args)) if args else spark.sql(sql)
        schema = frame.schema
        # One row more than asked for, to know whether there are more.
        table = frame.limit(max_rows + 1).toArrow()
    except PySparkException as exc:
        raise QueryFailedError(_message(exc)) from None
    except Exception as exc:
        raise QueryEngineError(f"The query engine failed: {exc}") from exc
    columns = [ResultColumn(f.name, f.dataType.simpleString()) for f in schema.fields]
    # By position, not by name: a query may return two columns with the same name.
    values = [table.column(i).to_pylist() for i in range(table.num_columns)]
    rows = [[_json(value) for value in row] for row in zip(*values, strict=True)]
    return QueryResult(columns=columns, rows=rows[:max_rows], truncated=len(rows) > max_rows)


def _message(error: PySparkException) -> str:
    # The first line names the problem; the rest is the plan and a JVM stack trace.
    return str(error).strip().splitlines()[0] if str(error).strip() else type(error).__name__


def _json(value: Any) -> JsonValue:
    """A value from Arrow as JSON can hold it, without losing precision."""
    match value:
        case None | bool() | int() | str():
            return value
        case float():
            # JSON has no NaN or infinity.
            return value if math.isfinite(value) else str(value)
        case Decimal():
            return str(value)
        case dt.datetime() | dt.date() | dt.time():
            return value.isoformat()
        case dt.timedelta():
            # ISO 8601, in seconds: P2D is PT172800S.
            seconds = value.total_seconds()
            return f"PT{int(seconds) if seconds.is_integer() else seconds}S"
        case bytes():
            return base64.b64encode(value).decode()
        case uuid.UUID():
            return str(value)
        case dict():
            return {str(k): _json(v) for k, v in value.items()}
        case list() | tuple():
            # Arrow gives a map as a list of (key, value) tuples.
            return [_json(item) for item in value]
        case _:
            return str(value)
