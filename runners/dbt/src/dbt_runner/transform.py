"""Runs a dbt project with dbt-spark on a Spark Connect session set up here.

dbt-spark has no Spark Connect method of its own. Its "session" method asks PySpark for
the process's SparkSession (getOrCreate), so the runner creates that session first, with
the catalogs of the run, and dbt then works through it.
"""

import json
import os
import socket
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from dbt_runner.spec import NodeResult, RunSpec, Spark
from dbt_runner.tokens import renewing

# dbt-spark asks for Hive support on every statement; a Spark Connect session cannot
# change that setting and warns each time. Harmless: catalogs are Iceberg's.
warnings.filterwarnings("ignore", message=r".*spark\.sql\.catalogImplementation.*")

PROFILE = "ternakdata"
TARGET = "run"

# Spark Connect's own default port, for an address without one.
SPARK_CONNECT_PORT = 15002
# Seconds to wait for the Spark Connect server to accept a connection.
CONNECT_TIMEOUT = 10

# dbt's statuses, by what they mean for the run.
STATUSES = {
    "success": "success",
    "pass": "success",
    "no-op": "success",
    "warn": "warn",
    "partial success": "warn",
    "skipped": "skipped",
}

# Kinds of node that write a table or view.
WRITES = {"model", "seed", "snapshot"}


class DbtFailed(Exception):
    """dbt stopped before running nodes, as on a compilation error."""


def session_conf(spark: Spark) -> dict[str, str]:
    """The Spark session's settings: the run's catalogs, and which one is the default."""
    conf = {"spark.sql.defaultCatalog": spark.default_catalog}
    for catalog in spark.catalogs:
        prefix = f"spark.sql.catalog.{catalog.name}"
        conf |= {
            prefix: "org.apache.iceberg.spark.SparkCatalog",
            f"{prefix}.type": "rest",
            f"{prefix}.uri": catalog.uri,
            f"{prefix}.warehouse": catalog.warehouse,
            # The object storage has no STS: Lakekeeper signs each file request.
            f"{prefix}.header.X-Iceberg-Access-Delegation": "remote-signing",
            # The run token. Iceberg renews it before it expires by exchanging it (RFC 8693)
            # at the control plane, for the catalog and for the requests Lakekeeper signs.
            token_setting(catalog.name): catalog.auth.token.get_secret_value(),
            f"{prefix}.oauth2-server-uri": catalog.auth.exchange_url,
        }
    return conf


def token_setting(catalog: str) -> str:
    """The session setting that holds a catalog's token, read when Spark loads the catalog."""
    return f"spark.sql.catalog.{catalog}.token"


def check_reachable(remote: str, timeout: float = CONNECT_TIMEOUT) -> None:
    """Raises DbtFailed when nothing listens at the Spark Connect address.

    The Spark Connect client would retry for about 12 minutes before it gives up: a run
    against a Spark server that is down should fail at once, saying so.
    """
    address = urlsplit(remote.split(";", 1)[0])
    host = address.hostname or "localhost"
    port = address.port or SPARK_CONNECT_PORT
    try:
        socket.create_connection((host, port), timeout=timeout).close()
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise DbtFailed(f"Spark Connect at {host}:{port} cannot be reached: {reason}") from None


def profiles(spec: RunSpec) -> dict[str, Any]:
    """profiles.yml for the run. JSON is YAML too."""
    output = {
        "type": "spark",
        "method": "session",
        # Only shown by dbt: the session is the one set up by the runner.
        "host": spec.spark.remote,
        "schema": spec.spark.default_namespace,
        # One at a time: every thread would share the one Spark Connect session.
        "threads": 1,
    }
    return {PROFILE: {"target": TARGET, "outputs": {TARGET: output}}}


def run_dbt(spec: RunSpec, project: Path, workdir: Path) -> tuple[bool, list[NodeResult]]:
    """Runs spec.command on the project's nodes it selects. Returns whether dbt
    succeeded, and every node.

    Raises DbtFailed when dbt stopped before running any node.
    """
    from pyspark.sql import SparkSession

    check_reachable(spec.spark.remote)
    os.environ["SPARK_REMOTE"] = spec.spark.remote
    conf: dict[str, Any] = session_conf(spec.spark)
    session = SparkSession.builder.remote(spec.spark.remote).config(map=conf).getOrCreate()
    auths = {catalog.name: catalog.auth for catalog in spec.spark.catalogs}
    try:
        with renewing(auths, lambda name, token: session.conf.set(token_setting(name), token)):
            result = _invoke(spec, project, workdir)
    finally:
        session.stop()

    results = getattr(result.result, "results", None)
    if results is None:
        if result.success:
            return True, []
        raise DbtFailed(_message(result.exception) or f"dbt {spec.command} failed")
    return result.success, [node_result(r, spec.spark.default_catalog) for r in results]


def _invoke(spec: RunSpec, project: Path, workdir: Path) -> Any:
    """dbt deps when the project has packages, then the spec's command. Returns dbt's
    result of the command."""
    from dbt.cli.main import dbtRunner

    profiles_dir = workdir / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "profiles.yml").write_text(json.dumps(profiles(spec)), encoding="utf-8")
    common = [
        "--project-dir", str(project),
        "--profiles-dir", str(profiles_dir),
        "--profile", PROFILE,
        "--target", TARGET,
        "--target-path", str(workdir / "target"),
        "--log-path", str(workdir / "logs"),
        "--no-send-anonymous-usage-stats",
        "--no-use-colors",
        "--no-version-check",
    ]  # fmt: skip
    runner = dbtRunner()
    if (project / "packages.yml").is_file() or (project / "dependencies.yml").is_file():
        deps = runner.invoke(["deps", *common])
        if not deps.success:
            raise DbtFailed(_message(deps.exception) or "dbt deps failed")
    return runner.invoke([*spec.dbt_args(), *common])


def node_result(result: Any, default_catalog: str) -> NodeResult:
    """One entry of dbt's run results, as the RunResult reports it."""
    node = result.node
    kind = str(getattr(node.resource_type, "value", node.resource_type))
    raw = str(getattr(result.status, "value", result.status))
    status = STATUSES.get(raw, "error")
    message = _message(result.message) if status != "success" else None
    return NodeResult(
        name=node.name,
        kind=kind,
        status=status,  # ty: ignore[invalid-argument-type]
        seconds=round(float(result.execution_time or 0), 3),
        message=message,
        relation=_relation(node, kind, default_catalog),
    )


def _relation(node: Any, kind: str, default_catalog: str) -> str | None:
    if kind not in WRITES or getattr(node.config, "materialized", None) == "ephemeral":
        return None
    schema = str(node.schema)
    # A schema written as catalog.namespace names its catalog already.
    qualified = schema if "." in schema else f"{default_catalog}.{schema}"
    return f"{qualified}.{node.alias or node.name}"


def _message(value: object) -> str | None:
    """dbt's message on one line, short enough to show."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:500] if text else None
