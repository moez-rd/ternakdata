"""QueryEngine backed by a Spark Connect server, with Iceberg catalogs on Lakekeeper.

Every run opens its own Spark Connect session and sets up only the catalogs it is
given, so one caller's session never holds another project's catalogs. It signs in to
Lakekeeper with one token, as the person or service account the query runs as: Lakekeeper
refuses a write, and any catalog not granted to them. The same token reads the catalogs'
volumes through Spark's `volume://` file system, which asks the volume signer. The Spark
Connect client blocks, so it runs in worker threads.
"""

import base64
import datetime as dt
import logging
import math
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from decimal import Decimal
from typing import Any, Protocol

import anyio
import grpc
from anyio import to_thread
from pyspark.errors import PySparkException
from pyspark.errors.exceptions.connect import SparkConnectGrpcException

from control_plane.issuer.subjects import ProjectSubject
from control_plane.ports import (
    JsonValue,
    PathNotFoundError,
    QueryArg,
    QueryCatalog,
    QueryEngineError,
    QueryFailedError,
    QueryResult,
    ResultColumn,
    TableNotFoundError,
    UnknownCatalogError,
)
from control_plane.spark.session import ConnectSession

logger = logging.getLogger(__name__)

# Seconds to wait for Spark to stop a query or close a session: a Spark that hangs never
# answers, and the caller holds a request and its transaction.
CLEAN_UP_TIMEOUT = 5.0

# How Iceberg reports a catalog that is gone, or that the token has no access to.
UNKNOWN_CATALOG = re.compile(r"NoSuchWarehouseException\) A warehouse '(.+)' does not exist")
# How the volume file system reports, below Spark's own error, what the volume signer refused.
REFUSED_PATH = re.compile(r"AccessDeniedException: (volume://.+?): ")

# Returns a token of the subject for the catalog server, valid for at least the given
# seconds.
QueryTokenIssuer = Callable[[ProjectSubject, float], str]

# Where Spark's `volume://` file system finds the volume signer.
VOLUME_SIGNER_URI = "spark.ternakdata.volume-signer.uri"


class _SparkSession(Protocol):
    def sql(self, sqlQuery: str, args: dict[str, Any] | None = None) -> Any: ...
    def interruptAll(self) -> Any: ...
    def stop(self) -> None: ...


# Opens an isolated Spark Connect session configured with `conf`.
SessionOpener = Callable[[Mapping[str, str]], _SparkSession]


class SparkConnectEngine:
    def __init__(
        self,
        url: str,
        catalog_uri: str,
        volume_signer_uri: str,
        timeout: float,
        query_token: QueryTokenIssuer,
        *,
        open_session: SessionOpener | None = None,
    ) -> None:
        """`url` is the Spark Connect address (sc://host:port); `catalog_uri` the Iceberg
        REST catalog and `volume_signer_uri` the volume signer as the Spark server reaches
        them."""
        self._url = url
        self._catalog_uri = catalog_uri
        self._volume_signer_uri = volume_signer_uri
        self._timeout = timeout
        self._query_token = query_token
        self._open_session: SessionOpener = open_session or self._connect

    async def run(
        self,
        subject: ProjectSubject,
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        conf = self._session_conf(subject, catalogs)
        spark: _SparkSession | None = None
        try:
            with anyio.fail_after(self._timeout):
                spark = await to_thread.run_sync(self._open, conf, abandon_on_cancel=True)
                return await to_thread.run_sync(
                    _fetch, spark, sql, max_rows, args, abandon_on_cancel=True
                )
        except TimeoutError:
            if spark is None:
                raise QueryEngineError(
                    f"Could not reach the query engine: no answer in {self._timeout:g} seconds"
                ) from None
            await _clean_up(spark.interruptAll)
            raise QueryFailedError(
                f"The query took longer than {self._timeout:g} seconds and was stopped"
            ) from None
        finally:
            if spark is not None:
                await _clean_up(spark.stop)

    def _open(self, conf: dict[str, str]) -> _SparkSession:
        try:
            return self._open_session(conf)
        except Exception as exc:
            raise QueryEngineError(f"Could not reach the query engine: {_reason(exc)}") from exc

    def _connect(self, conf: Mapping[str, str]) -> ConnectSession:
        return ConnectSession(self._url, conf)

    def _session_conf(
        self, subject: ProjectSubject, catalogs: Sequence[QueryCatalog]
    ) -> dict[str, str]:
        # The token must outlast the query: Spark sends it with every catalog call, and
        # Lakekeeper checks it again for each file read (remote signing).
        token = self._query_token(subject, self._timeout + 30)
        conf = {
            # Already refused by check_query; set here as well, in the session itself.
            "spark.sql.variable.substitute": "false",
            # Files of volumes, as binaryFile.`volume://…`: check_query refuses any other.
            "spark.sql.runSQLOnFiles": "true",
            # A volume:// file system holds its session's token: Hadoop must never hand
            # it to another session, whose catalog of the same name is another project's.
            "fs.volume.impl.disable.cache": "true",
            VOLUME_SIGNER_URI: self._volume_signer_uri,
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
                # The token lasts the whole query; Iceberg must not try to refresh it.
                f"{prefix}.token": token,
                f"{prefix}.token-refresh-enabled": "false",
            }
        return conf


async def _clean_up(call: Callable[[], object]) -> None:
    """Runs `call`, also after the caller was cancelled, without failing or waiting long."""
    with anyio.move_on_after(CLEAN_UP_TIMEOUT, shield=True) as scope:
        try:
            await to_thread.run_sync(call, abandon_on_cancel=True)
        except Exception as exc:
            logger.warning("Cleaning up a Spark session failed: %s", _reason(exc))
    if scope.cancelled_caught:
        logger.warning("Cleaning up a Spark session took over %g seconds", CLEAN_UP_TIMEOUT)


def _fetch(
    spark: _SparkSession, sql: str, max_rows: int, args: Mapping[str, QueryArg] | None
) -> QueryResult:
    try:
        # Spark binds the named parameters (:name) itself.
        frame = spark.sql(sql, args=dict(args)) if args else spark.sql(sql)
        schema = frame.schema
        # One row more than asked for, to know whether there are more.
        table = frame.limit(max_rows + 1).toArrow()
    except PySparkException as exc:
        if _unavailable(exc):
            raise QueryEngineError(f"The query engine failed: {_reason(exc)}") from exc
        raise _failure(exc) from None
    except Exception as exc:
        raise QueryEngineError(f"The query engine failed: {_reason(exc)}") from exc
    columns = [ResultColumn(f.name, f.dataType.simpleString()) for f in schema.fields]
    # By position, not by name: a query may return two columns with the same name.
    values = [table.column(i).to_pylist() for i in range(table.num_columns)]
    rows = [[_json(value) for value in row] for row in zip(*values, strict=True)]
    return QueryResult(columns=columns, rows=rows[:max_rows], truncated=len(rows) > max_rows)


def _unavailable(error: Exception) -> bool:
    if isinstance(error, SparkConnectGrpcException):
        return error.getGrpcStatusCode() == grpc.StatusCode.UNAVAILABLE
    return isinstance(error, grpc.Call) and error.code() == grpc.StatusCode.UNAVAILABLE


def _reason(error: Exception) -> str:
    # Of a Spark that is gone, gRPC tells many lines, with its address.
    return "it is not running" if _unavailable(error) else str(error)


def _failure(error: PySparkException) -> QueryFailedError:
    message = _message(error)
    # Lakekeeper answers the same for what is not there and what the subject may not see.
    if error.getCondition() == "TABLE_OR_VIEW_NOT_FOUND":
        # As `catalog`.`namespace`.`table`.
        if name := (error.getMessageParameters() or {}).get("relationName"):
            return TableNotFoundError(name.replace("`", ""))
    elif error.getCondition() == "PATH_NOT_FOUND":
        if path := (error.getMessageParameters() or {}).get("path"):
            return PathNotFoundError(path)
    elif refused := REFUSED_PATH.search(str(error)):
        return PathNotFoundError(refused[1])
    elif unknown := UNKNOWN_CATALOG.search(message):
        return UnknownCatalogError(unknown[1])
    return QueryFailedError(message)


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
