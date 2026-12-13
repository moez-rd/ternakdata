import socket
import sys
from pathlib import Path

import pytest

from dbt_runner import local_spark
from dbt_runner.local_spark import (
    SparkFailed,
    driver_memory,
    memory_limit,
    server_command,
)


def test_the_memory_limit_is_read_from_the_cgroup(tmp_path: Path) -> None:
    limit = tmp_path / "memory.max"

    limit.write_text("4294967296\n")
    assert memory_limit(limit) == 4 << 30
    limit.write_text("max\n")
    assert memory_limit(limit) is None
    assert memory_limit(tmp_path / "missing") is None


@pytest.mark.parametrize(
    ("limit", "heap"),
    [(4 << 30, "2048m"), (2 << 30, "1024m"), (512 << 20, "512m"), (None, "1g")],
)
def test_spark_gets_half_the_memory(limit: int | None, heap: str) -> None:
    assert driver_memory(limit) == heap


def test_the_server_listens_inside_the_container_only() -> None:
    command = server_command(Path("/opt/spark"), "2048m")
    settings = dict(
        command[at + 1].split("=", 1) for at, part in enumerate(command) if part == "--conf"
    )

    assert command[0] == str(Path("/opt/spark/bin/spark-submit"))
    assert command[command.index("--driver-memory") + 1] == "2048m"
    assert settings["spark.connect.grpc.binding.address"] == "127.0.0.1"
    assert settings["spark.driver.bindAddress"] == "127.0.0.1"
    assert settings["spark.ui.enabled"] == "false"
    # Nothing secret on its command line: the catalogs and tokens are set on the session.
    assert not [key for key in settings if key.startswith("spark.sql.catalog.")]


def test_a_missing_spark_fails_saying_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SPARK_HOME", str(tmp_path))

    with pytest.raises(SparkFailed, match="could not start"), local_spark.local_spark():
        pass


def test_a_spark_that_stops_while_starting_fails_saying_so(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stopping = [sys.executable, "-c", "raise SystemExit(3)"]
    monkeypatch.setattr(local_spark, "server_command", lambda *_: stopping)
    # On a developer's machine, the shared Spark Connect server may hold the usual port.
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        monkeypatch.setattr(local_spark, "PORT", probe.getsockname()[1])

    with (
        pytest.raises(SparkFailed, match=r"stopped while starting \(exit code 3\)"),
        local_spark.local_spark(),
    ):
        pass
