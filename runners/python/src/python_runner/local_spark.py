"""The run's own Spark: a Spark Connect server started inside the run's container, for
this run alone, and stopped with it.

It listens on 127.0.0.1 only, so nothing outside the container can reach it, another run
included. Code the run sends Spark (a UDF) runs here, never on the shared Spark Connect
server, which serves only SQL the control plane has checked: in Python workers of this
Python, with the PYTHONPATH the code has (the main file's folder and the run's
environment), so a UDF imports what the code imports.
"""

import os
import socket
import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

PORT = 15002
REMOTE = f"sc://127.0.0.1:{PORT}"
# Seconds the server may take to start; about 10 is usual.
START_TIMEOUT = 120
# The container's memory limit (cgroup v2): bytes, or "max" when there is none.
MEMORY_LIMIT = Path("/sys/fs/cgroup/memory.max")
# Of that limit, what Spark's heap gets: the code, its Python workers and the JVM's own
# memory share the rest.
HEAP_SHARE = 0.5
MIN_HEAP_MB = 512
# Spark's own default, without a limit to go by.
DEFAULT_HEAP = "1g"

# A catalog without tables (runners/spark-catalog), which refuses them with what to write.
NO_TABLES = "ternakdata.catalog.NoTables"
# The default catalog until a session sets the run's: a name no catalog of a project can have.
NO_DEFAULT = "no-default"

SETTINGS = {
    # Static: Iceberg's SQL extensions (MERGE INTO, CALL) must be set at start.
    "spark.sql.extensions": "org.apache.iceberg.spark.extensions.IcebergSparkSessionExtensions",
    # At the server, so that they hold for every session the code makes. A table in Spark's own
    # catalog would be lost with the container.
    "spark.sql.defaultCatalog": NO_DEFAULT,
    f"spark.sql.catalog.{NO_DEFAULT}": NO_TABLES,
    "spark.sql.catalog.spark_catalog": NO_TABLES,
    # A volume:// file system holds the catalog token of its time: made new for each use.
    "spark.hadoop.fs.volume.impl.disable.cache": "true",
    # Reachable from inside the container only.
    "spark.connect.grpc.binding.address": "127.0.0.1",
    "spark.connect.grpc.binding.port": str(PORT),
    "spark.driver.bindAddress": "127.0.0.1",
    "spark.driver.host": "127.0.0.1",
    "spark.ui.enabled": "false",
    "spark.log.level": "WARN",
}


class SparkFailed(Exception):
    """The run's Spark could not start. The message is safe to show."""


def memory_limit(path: Path = MEMORY_LIMIT) -> int | None:
    """The container's memory limit in bytes, or None without one."""
    try:
        text = path.read_text(encoding="ascii").strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def driver_memory(limit: int | None) -> str:
    """Spark's heap, as spark-submit takes it, for a container with `limit` bytes."""
    if limit is None:
        return DEFAULT_HEAP
    return f"{max(MIN_HEAP_MB, int(limit * HEAP_SHARE) >> 20)}m"


def server_command(spark_home: Path, heap: str) -> list[str]:
    """spark-submit, starting a Spark Connect server in this process's foreground."""
    command = [
        str(spark_home / "bin" / "spark-submit"),
        "--class", "org.apache.spark.sql.connect.service.SparkConnectServer",
        "--name", "Ternakdata run",
        "--master", "local[*]",
        "--driver-memory", heap,
    ]  # fmt: skip
    for key, value in SETTINGS.items():
        command += ["--conf", f"{key}={value}"]
    return command


def server_env() -> dict[str, str]:
    """The server's environment: its Python workers run this Python."""
    return os.environ | {"PYSPARK_PYTHON": sys.executable}


@contextmanager
def local_spark() -> Generator[str]:
    """Starts the run's Spark and gives its address; stops it on the way out.

    Raises SparkFailed when it cannot start.
    """
    spark_home = Path(os.environ.get("SPARK_HOME", "/opt/spark"))
    command = server_command(spark_home, driver_memory(memory_limit()))
    try:
        # Its output goes to the run's log (stderr), never to stdout, which holds the result.
        server = subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=2, stderr=2, env=server_env()
        )
    except OSError as exc:
        raise SparkFailed(f"The run's Spark could not start: {exc.strerror or exc}") from None
    try:
        _wait_until_listening(server)
        yield REMOTE
    finally:
        _stop(server)


def _wait_until_listening(server: subprocess.Popen[bytes], timeout: float = START_TIMEOUT) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if server.poll() is not None:
            raise SparkFailed(
                f"The run's Spark stopped while starting (exit code {server.returncode}): "
                "its reason is in the log"
            )
        try:
            socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
            return
        except OSError:
            time.sleep(0.25)
    raise SparkFailed(f"The run's Spark did not start within {timeout:.0f} seconds")


def _stop(server: subprocess.Popen[bytes]) -> None:
    server.terminate()
    try:
        server.wait(timeout=20)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()
