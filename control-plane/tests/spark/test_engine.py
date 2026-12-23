"""The Spark adapter exercised across SparkConnectEngine.run without a Spark server."""

import datetime as dt
import itertools
import threading
import uuid
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import anyio
import pytest
from pyspark.errors import PySparkException

from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import (
    QueryCatalog,
    QueryEngineError,
    QueryFailedError,
    ResultColumn,
)
from control_plane.spark import engine as engine_module
from control_plane.spark.engine import VOLUME_SIGNER_URI, SparkConnectEngine

pytestmark = pytest.mark.anyio

PROJECT = uuid.UUID("01a24a9e-6ded-7529-9ec5-3b32d7c58cf1")
CATALOG = QueryCatalog("prod", PROJECT, uuid.uuid7())
MAX = ProjectSubject(PROJECT, uuid.uuid7(), Access.READ)
SAMPLE_UUID = uuid.UUID("0196d83f-561e-77d6-89cb-95f7510f4389")


@dataclass(frozen=True)
class _FakeType:
    name: str

    def simpleString(self) -> str:
        return self.name


@dataclass(frozen=True)
class _FakeField:
    name: str
    dataType: _FakeType


@dataclass(frozen=True)
class _FakeSchema:
    fields: list[_FakeField]


class _FakeColumn:
    def __init__(self, values: list[Any]) -> None:
        self._values = values

    def to_pylist(self) -> list[Any]:
        return list(self._values)


class _FakeTable:
    def __init__(self, columns: list[list[Any]]) -> None:
        self._columns = columns
        self.num_columns = len(columns)

    def column(self, index: int) -> _FakeColumn:
        return _FakeColumn(self._columns[index])


class _FakeDataFrame:
    def __init__(
        self,
        schema: _FakeSchema,
        rows: Sequence[Sequence[Any]],
        limit_calls: list[int],
    ) -> None:
        self.schema = schema
        self._rows = list(rows)
        self._limit_calls = limit_calls

    def limit(self, n: int) -> _FakeDataFrame:
        self._limit_calls.append(n)
        return _FakeDataFrame(self.schema, self._rows[:n], self._limit_calls)

    def toArrow(self) -> _FakeTable:
        if not self._rows:
            return _FakeTable([[] for _ in self.schema.fields])
        columns = [list(col) for col in zip(*self._rows, strict=True)]
        return _FakeTable(columns)


class _FakeSparkSession:
    def __init__(
        self,
        fields: list[_FakeField] | None = None,
        rows: Sequence[Sequence[Any]] = (),
        error: Exception | None = None,
        block_until_interrupted: bool = False,
    ) -> None:
        self._schema = _FakeSchema(fields or [_FakeField("value", _FakeType("string"))])
        self._rows = list(rows)
        self._error = error
        self._block = block_until_interrupted
        self._interrupt_event = threading.Event()
        self.sql_calls: list[tuple[str, dict[str, Any] | None]] = []
        self.limit_calls: list[int] = []
        self.interrupted = False
        self.stopped = False

    def sql(self, sqlQuery: str, args: dict[str, Any] | None = None) -> _FakeDataFrame:
        self.sql_calls.append((sqlQuery, args))
        if self._block:
            self._interrupt_event.wait(timeout=5)
        if self._error is not None:
            raise self._error
        return _FakeDataFrame(self._schema, self._rows, self.limit_calls)

    def interruptAll(self) -> list[str]:
        self.interrupted = True
        self._interrupt_event.set()
        return []

    def stop(self) -> None:
        self.stopped = True


def _make_engine(
    session: _FakeSparkSession | None = None,
    *,
    timeout: float = 60,
    open_error: Exception | None = None,
) -> tuple[SparkConnectEngine, list[dict[str, str]], _FakeSparkSession]:
    opened_confs: list[dict[str, str]] = []
    issued = itertools.count(1)
    target = session or _FakeSparkSession()

    def open_session(conf: Mapping[str, str]) -> _FakeSparkSession:
        opened_confs.append(dict(conf))
        if open_error is not None:
            raise open_error
        return target

    def issue(subject: ProjectSubject, valid_for: float) -> str:
        return f"{subject}-for-{valid_for:g}s-{next(issued)}"

    engine = SparkConnectEngine(
        "sc://spark:15002",
        "http://lakekeeper:8181/catalog",
        "http://control-plane:8000/volume-signer",
        timeout=timeout,
        query_token=issue,
        open_session=open_session,
    )
    return engine, opened_confs, target


async def test_session_has_only_the_given_catalogs() -> None:
    engine, confs, spark = _make_engine()

    await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    (conf,) = confs
    assert conf["spark.sql.catalog.prod"] == "org.apache.iceberg.spark.SparkCatalog"
    assert conf["spark.sql.catalog.prod.uri"] == "http://lakekeeper:8181/catalog"
    assert conf["spark.sql.catalog.prod.warehouse"] == f"{PROJECT}/prod"
    assert conf["spark.sql.variable.substitute"] == "false"
    catalogs = {key.split(".")[3] for key in conf if key.startswith("spark.sql.catalog.")}
    assert catalogs == {"prod"}
    assert spark.stopped is True


async def test_session_reads_volumes_through_the_volume_signer_only() -> None:
    engine, confs, _ = _make_engine()

    await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    (conf,) = confs
    assert conf[VOLUME_SIGNER_URI] == "http://control-plane:8000/volume-signer"
    # Files by path: check_query lets through `volume://` paths only.
    assert conf["spark.sql.runSQLOnFiles"] == "true"
    # Each session its own file system, holding its own token.
    assert conf["fs.volume.impl.disable.cache"] == "true"


async def test_one_token_of_the_subject_serves_every_catalog_and_outlasts_the_query() -> None:
    other = QueryCatalog("lab", PROJECT, uuid.uuid7())
    engine, confs, _ = _make_engine()

    await engine.run(MAX, [CATALOG, other], "SELECT 1", max_rows=10)

    (conf,) = confs
    for catalog in (CATALOG, other):
        name = catalog.name
        assert conf[f"spark.sql.catalog.{name}.token"] == f"{MAX}-for-90s-1"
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
        (SAMPLE_UUID, str(SAMPLE_UUID)),
        ([Decimal("1.0"), None], ["1.0", None]),
        ({"x": Decimal("2")}, {"x": "2"}),
        ([("k", 1)], [["k", 1]]),
    ],
)
async def test_values_become_json(value: object, expected: object) -> None:
    session = _FakeSparkSession(rows=[[value]])
    engine, _, _ = _make_engine(session)

    result = await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert result.rows == [[expected]]


async def test_truncation_and_duplicate_column_names() -> None:
    fields = [_FakeField("id", _FakeType("bigint")), _FakeField("id", _FakeType("string"))]
    session = _FakeSparkSession(fields=fields, rows=[[1, "a"], [2, "b"], [3, "c"]])
    engine, _, spark = _make_engine(session)

    result = await engine.run(MAX, [CATALOG], "SELECT 1 AS id, 'a' AS id", max_rows=2)

    assert result.columns == [ResultColumn("id", "bigint"), ResultColumn("id", "string")]
    assert result.rows == [[1, "a"], [2, "b"]]
    assert result.truncated is True
    assert session.limit_calls == [3]
    assert spark.stopped is True


async def test_exact_and_empty_results_are_not_truncated() -> None:
    fields = [_FakeField("id", _FakeType("bigint"))]
    exact_session = _FakeSparkSession(fields=fields, rows=[[1], [2]])
    engine, _, _ = _make_engine(exact_session)
    assert (await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=2)).truncated is False

    empty_session = _FakeSparkSession(fields=fields, rows=[])
    empty_engine, _, _ = _make_engine(empty_session)
    empty_result = await empty_engine.run(MAX, [CATALOG], "SELECT 1", max_rows=2)
    assert empty_result.rows == []
    assert empty_result.truncated is False


async def test_parameters_are_forwarded_as_bound_args() -> None:
    session = _FakeSparkSession()
    engine, _, _ = _make_engine(session)

    await engine.run(MAX, [CATALOG], "SELECT :n", max_rows=10, args={"n": 42})
    await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert session.sql_calls == [("SELECT :n", {"n": 42}), ("SELECT 1", None)]


async def test_timeout_interrupts_and_stops_session() -> None:
    session = _FakeSparkSession(block_until_interrupted=True)
    engine, _, spark = _make_engine(session, timeout=0.05)

    with pytest.raises(
        QueryFailedError, match="The query took longer than 0.05 seconds and was stopped"
    ):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert spark.interrupted is True
    assert spark.stopped is True


async def test_open_error_maps_to_query_engine_error() -> None:
    engine, _, spark = _make_engine(open_error=OSError("refused"))

    with pytest.raises(QueryEngineError, match="Could not reach the query engine: refused"):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert spark.stopped is False


async def test_pyspark_error_maps_to_first_line_and_stops_session() -> None:
    session = _FakeSparkSession(error=PySparkException("syntax error\nplan details\nstack"))
    engine, _, spark = _make_engine(session)

    with pytest.raises(QueryFailedError) as exc_info:
        await engine.run(MAX, [CATALOG], "SELECT bad", max_rows=10)

    assert str(exc_info.value) == "syntax error"
    assert spark.stopped is True


class _TableNotFound(PySparkException):
    """What Spark Connect raises for a table that is missing, or hidden by the catalog
    server."""

    def __init__(self, name: str) -> None:
        super().__init__(f"[TABLE_OR_VIEW_NOT_FOUND] The table or view {name} cannot be found.")
        self.name = name

    def getCondition(self) -> str:
        return "TABLE_OR_VIEW_NOT_FOUND"

    def getMessageParameters(self) -> dict[str, str]:
        return {"relationName": self.name}


class _PathNotFound(PySparkException):
    """What Spark Connect raises for a file or folder that is missing."""

    def __init__(self, path: str) -> None:
        super().__init__(f"[PATH_NOT_FOUND] Path does not exist: {path}. SQLSTATE: 42K03")
        self.path = path

    def getCondition(self) -> str:
        return "PATH_NOT_FOUND"

    def getMessageParameters(self) -> dict[str, str]:
        return {"path": self.path}


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (
            _TableNotFound("`prod`.`bronze`.`orders`.`snapshots`"),
            "Table prod.bronze.orders.snapshots not found, or you have no access",
        ),
        (
            PySparkException(
                "(org.apache.iceberg.exceptions.NoSuchWarehouseException) A warehouse 'prod' does "
                "not exist\n\nJVM stacktrace:\n..."
            ),
            "Catalog prod not found, or you have no access",
        ),
        (
            PySparkException(
                "[FAILED_TO_CREATE_PLAN_FOR_DIRECT_QUERY] Failed to create plan for direct query "
                "on files: text SQLSTATE: 58030\n\nJVM stacktrace:\n...\nCaused by: "
                "java.nio.file.AccessDeniedException: volume://prod/raw/files/a: The token "
                "reaches no volumes in 'prod.raw'\n..."
            ),
            "File or folder volume://prod/raw/files/a not found, or you have no access",
        ),
        (
            _PathNotFound("volume://prod/raw/files/a"),
            "File or folder volume://prod/raw/files/a not found, or you have no access",
        ),
    ],
)
async def test_what_the_subject_does_not_find_is_named(
    error: PySparkException, message: str
) -> None:
    engine, _, _ = _make_engine(_FakeSparkSession(error=error))

    with pytest.raises(QueryFailedError) as exc_info:
        await engine.run(MAX, [CATALOG], "SELECT * FROM prod.bronze.orders", max_rows=10)

    assert str(exc_info.value) == message


async def test_unexpected_error_maps_to_query_engine_error_and_stops_session() -> None:
    session = _FakeSparkSession(error=RuntimeError("boom"))
    engine, _, spark = _make_engine(session)

    with pytest.raises(QueryEngineError, match="The query engine failed: boom"):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert spark.stopped is True


class _StuckSparkSession(_FakeSparkSession):
    """Its calls named in `stuck` do not return before `released`."""

    def __init__(self, *stuck: str, released: threading.Event) -> None:
        super().__init__(block_until_interrupted="sql" in stuck)
        self._stuck = stuck
        self._released = released

    def interruptAll(self) -> list[str]:
        if "interruptAll" in self._stuck:
            self._released.wait(timeout=30)
        return super().interruptAll()

    def stop(self) -> None:
        super().stop()
        if "stop" in self._stuck:
            self._released.wait(timeout=30)


@pytest.fixture
def released(monkeypatch: pytest.MonkeyPatch) -> Iterator[threading.Event]:
    """Lets the stuck calls go at the end, so that their threads end too."""
    monkeypatch.setattr(engine_module, "CLEAN_UP_TIMEOUT", 0.05)
    event = threading.Event()
    yield event
    event.set()


async def test_a_session_that_does_not_close_does_not_hold_the_result(
    released: threading.Event,
) -> None:
    engine, _, spark = _make_engine(_StuckSparkSession("stop", released=released))

    with anyio.fail_after(5):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert spark.stopped is True


async def test_a_query_that_cannot_be_interrupted_still_times_out(
    released: threading.Event,
) -> None:
    session = _StuckSparkSession("sql", "interruptAll", "stop", released=released)
    engine, _, _ = _make_engine(session, timeout=0.05)

    with anyio.fail_after(5), pytest.raises(QueryFailedError, match="took longer than 0.05"):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)


async def test_an_engine_that_does_not_answer_times_out(released: threading.Event) -> None:
    def open_session(conf: Mapping[str, str]) -> _FakeSparkSession:
        released.wait(timeout=30)
        return _FakeSparkSession()

    engine = SparkConnectEngine(
        "sc://spark:15002", "", "", 0.05, lambda subject, valid_for: "", open_session=open_session
    )

    with anyio.fail_after(5), pytest.raises(QueryEngineError, match="no answer in 0.05 seconds"):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)


async def test_a_cancelled_query_still_closes_its_session() -> None:
    engine, _, spark = _make_engine(_FakeSparkSession(block_until_interrupted=True))

    with anyio.move_on_after(0.05):
        await engine.run(MAX, [CATALOG], "SELECT 1", max_rows=10)

    assert spark.stopped is True
