"""SparkConnectEngine with the real Spark Connect client, against a small server of its own."""

import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import anyio
import grpc
import pyarrow as pa
import pytest
from pyspark.sql.connect.client.reattach import ExecutePlanResponseReattachableIterator
from pyspark.sql.connect.proto import base_pb2 as pb2
from pyspark.sql.connect.proto import base_pb2_grpc as pb2_grpc

from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import QueryEngineError
from control_plane.spark import session as session_module
from control_plane.spark.engine import VOLUME_SIGNER_URI, SparkConnectEngine
from control_plane.spark.session import ConnectSession

pytestmark = pytest.mark.anyio

MAX = ProjectSubject(uuid.uuid7(), uuid.uuid7(), Access.READ)


class _SparkServer(pb2_grpc.SparkConnectServiceServicer):
    """Answers every query with one row, `id` 1."""

    def __init__(self) -> None:
        self.executed: list[pb2.ExecutePlanRequest] = []
        self.released: list[str] = []
        self.conf: dict[str, str] = {}
        self.releasing = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.gone = False
        self.dies_on_query = False

    def Config(self, request, context):
        if self.gone:
            context.abort(grpc.StatusCode.UNAVAILABLE, "gone")
        self.conf |= {pair.key: pair.value for pair in request.operation.set.pairs}
        return pb2.ConfigResponse(session_id=request.session_id)

    def AnalyzePlan(self, request, context):
        response = pb2.AnalyzePlanResponse(session_id=request.session_id)
        field = response.schema.schema.struct.fields.add(name="id")
        field.data_type.long.SetInParent()
        return response

    def ExecutePlan(self, request, context):
        self.executed.append(request)
        if self.dies_on_query:
            context.abort(grpc.StatusCode.UNAVAILABLE, "gone")
        batch = pa.record_batch({"id": pa.array([1], pa.int64())})
        sink = pa.BufferOutputStream()
        with pa.ipc.new_stream(sink, batch.schema) as writer:
            writer.write_batch(batch)
        response = pb2.ExecutePlanResponse(session_id=request.session_id, response_id="1")
        response.arrow_batch.row_count = 1
        response.arrow_batch.data = sink.getvalue().to_pybytes()
        yield response
        done = pb2.ExecutePlanResponse(session_id=request.session_id, response_id="2")
        done.result_complete.SetInParent()
        yield done

    def ReleaseExecute(self, request, context):
        return pb2.ReleaseExecuteResponse(session_id=request.session_id)

    def ReleaseSession(self, request, context):
        if self.gone:
            context.abort(grpc.StatusCode.UNAVAILABLE, "gone")
        self.releasing.set()
        self.release.wait(timeout=30)
        self.released.append(request.session_id)
        return pb2.ReleaseSessionResponse(session_id=request.session_id)


@pytest.fixture
def spark() -> Iterator[tuple[_SparkServer, str]]:
    servicer = _SparkServer()
    server = grpc.server(ThreadPoolExecutor(max_workers=4))
    pb2_grpc.add_SparkConnectServiceServicer_to_server(servicer, server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    yield servicer, f"sc://127.0.0.1:{port}"
    servicer.release.set()
    server.stop(grace=None).wait()


def _engine(url: str) -> SparkConnectEngine:
    return SparkConnectEngine(
        url, "", "http://control-plane:8000/volume-signer", 20, lambda subject, valid_for: ""
    )


async def test_a_query_does_not_touch_the_pool_that_closing_any_session_shuts_down(
    spark: tuple[_SparkServer, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    start_thread = ThreadPoolExecutor._adjust_thread_count

    def start_thread_checked(pool: ThreadPoolExecutor) -> None:
        # Garbage collection may close an old session right here, where `submit` holds the
        # pool's lock: shutting the pool down then waits for that lock for good.
        if pool is ExecutePlanResponseReattachableIterator._release_thread_pool_instance:
            raise AssertionError("the client's shared release pool is in use")
        start_thread(pool)

    monkeypatch.setattr(ThreadPoolExecutor, "_adjust_thread_count", start_thread_checked)
    server, url = spark
    engine = _engine(url)

    result = await engine.run(MAX, [], "SELECT 1 AS id", max_rows=10)

    assert result.rows == [[1]]
    assert server.conf[VOLUME_SIGNER_URI] == "http://control-plane:8000/volume-signer"
    # The session was closed on the server as well.
    assert server.released == [server.executed[0].session_id]


async def test_a_session_that_does_not_close_does_not_block_the_next_one(
    spark: tuple[_SparkServer, str],
) -> None:
    server, url = spark
    server.release.clear()
    engine = _engine(url)

    with anyio.fail_after(15):
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(engine.run, MAX, [], "SELECT 1 AS id", 10)
            await anyio.to_thread.run_sync(server.releasing.wait, 10)

            session = await anyio.to_thread.run_sync(
                ConnectSession, url, {}, abandon_on_cancel=True
            )

            assert server.released == []
            server.release.set()
            await anyio.to_thread.run_sync(session.stop)


async def test_a_spark_that_is_gone_is_given_up_at_once_when_closing(
    spark: tuple[_SparkServer, str],
) -> None:
    server, url = spark
    session = ConnectSession(url, {})
    server.gone = True

    with anyio.fail_after(5):
        with pytest.raises(Exception, match="gone"):
            await anyio.to_thread.run_sync(session.stop, abandon_on_cancel=True)

    assert session._spark.is_stopped


@pytest.mark.filterwarnings("ignore:.*RETRIES_EXCEEDED")
@pytest.mark.parametrize(
    ("dies", "message"),
    [
        ("gone", "Could not reach the query engine: it is not running"),
        ("dies_on_query", "The query engine failed: it is not running"),
    ],
)
async def test_a_spark_that_is_not_running_is_told_in_one_line(
    spark: tuple[_SparkServer, str], monkeypatch: pytest.MonkeyPatch, dies: str, message: str
) -> None:
    monkeypatch.setattr(session_module, "MAX_RETRIES", 1)
    server, url = spark
    setattr(server, dies, True)

    with pytest.raises(QueryEngineError) as error:
        await _engine(url).run(MAX, [], "SELECT 1 AS id", max_rows=10)

    assert str(error.value) == message
