"""Runs a dbt project with dbt-spark, on a Spark Connect session of the run's own Spark
(dbt_runner.local_spark).

dbt-spark has no Spark Connect method of its own. Its "session" method asks PySpark for
the process's SparkSession (getOrCreate), so the runner creates that session first, with
the catalogs of the run, and dbt then works through it.
"""

import json
import os
import warnings
from pathlib import Path
from typing import Any

from dbt_runner.spark_errors import with_access
from dbt_runner.spec import NodeResult, RunAuth, RunSpec, Spark
from dbt_runner.tokens import renewing

# dbt-spark asks for Hive support on every statement; a Spark Connect session cannot
# change that setting and warns each time. Harmless: catalogs are Iceberg's.
warnings.filterwarnings("ignore", message=r".*spark\.sql\.catalogImplementation.*")

PROFILE = "ternakdata"
TARGET = "run"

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


def session_conf(spark: Spark, auth: RunAuth) -> dict[str, str]:
    """The Spark session's settings: the run's catalogs, each with the run token, and which
    catalog and namespace a name without them is in."""
    conf = {
        "spark.sql.defaultCatalog": spark.default_catalog,
        # Files of the catalogs' volumes, as volume://<catalog>/…, with the run token.
        "spark.ternakdata.volume-signer.uri": spark.volume_signer_uri,
        # A new volume:// file system for each use, with the token of that moment.
        "fs.volume.impl.disable.cache": "true",
    }
    for catalog in spark.catalogs:
        prefix = f"spark.sql.catalog.{catalog.name}"
        conf |= {
            prefix: "org.apache.iceberg.spark.SparkCatalog",
            f"{prefix}.type": "rest",
            f"{prefix}.uri": catalog.uri,
            f"{prefix}.warehouse": catalog.warehouse,
            # The object storage has no STS: Lakekeeper signs each file request.
            f"{prefix}.header.X-Iceberg-Access-Delegation": "remote-signing",
            # DROP TABLE … PURGE: Lakekeeper deletes the files. Spark would drop the table first,
            # and Lakekeeper signs nothing for a table that is gone.
            f"{prefix}.rest-catalog-purge": "true",
            # The run token. Iceberg renews it before it expires by exchanging it (RFC 8693)
            # at the control plane, for the catalog and for the requests Lakekeeper signs.
            token_setting(catalog.name): auth.token.get_secret_value(),
            f"{prefix}.oauth2-server-uri": auth.exchange_url,
        }
    # dbt-spark names the view a snapshot is merged from without a namespace.
    conf[f"spark.sql.catalog.{spark.default_catalog}.default-namespace"] = spark.default_namespace
    return conf


def token_setting(catalog: str) -> str:
    """The session setting that holds a catalog's token, read when Spark loads the catalog."""
    return f"spark.sql.catalog.{catalog}.token"


def profiles(spec: RunSpec, remote: str) -> dict[str, Any]:
    """profiles.yml for the run. JSON is YAML too."""
    output = {
        "type": "spark",
        "method": "session",
        # Only shown by dbt: the session is the one set up by the runner.
        "host": remote,
        "schema": spec.spark.default_namespace,
        # One at a time: every thread would share the one Spark Connect session.
        "threads": 1,
    }
    return {PROFILE: {"target": TARGET, "outputs": {TARGET: output}}}


def run_dbt(
    spec: RunSpec, project: Path, workdir: Path, remote: str
) -> tuple[bool, list[NodeResult]]:
    """Runs spec.command on the project's nodes it selects, on the Spark Connect server at
    `remote`. Returns whether dbt succeeded, and every node.

    Raises DbtFailed when dbt stopped before running any node.
    """
    from pyspark.sql import SparkSession

    os.environ["SPARK_REMOTE"] = remote
    conf: dict[str, Any] = session_conf(spec.spark, spec.auth)
    session = SparkSession.builder.remote(remote).config(map=conf).getOrCreate()

    def hand_on(token: str) -> None:
        for catalog in spec.spark.catalogs:
            session.conf.set(token_setting(catalog.name), token)

    try:
        # May be new, and dbt only creates the namespaces its models name.
        default = f"`{spec.spark.default_catalog}`.`{spec.spark.default_namespace}`"
        session.sql(f"CREATE NAMESPACE IF NOT EXISTS {default}")
        with renewing(spec.auth, hand_on):
            result = _invoke(spec, project, workdir, remote)
    finally:
        session.stop()

    results = getattr(result.result, "results", None)
    if results is None:
        if result.success:
            return True, []
        raise DbtFailed(_message(result.exception) or f"dbt {spec.command} failed")
    return result.success, [node_result(r, spec.spark.default_catalog) for r in results]


def install_packages(project: Path, workdir: Path) -> None:
    """dbt deps, when the project has packages: part of fetching the code, so the run may
    still reach the internet. Runs none of the project's code.

    Raises DbtFailed when the packages cannot be installed.
    """
    from dbt.cli.main import dbtRunner

    if not ((project / "packages.yml").is_file() or (project / "dependencies.yml").is_file()):
        return
    deps = dbtRunner().invoke(["deps", *_options(project, workdir)])
    if not deps.success:
        raise DbtFailed(_message(deps.exception) or "dbt deps failed")


def _options(project: Path, workdir: Path) -> list[str]:
    """What every dbt command of the run is given."""
    return [
        "--project-dir", str(project),
        "--target-path", str(workdir / "target"),
        "--log-path", str(workdir / "logs"),
        "--no-send-anonymous-usage-stats",
        "--no-use-colors",
        "--no-version-check",
    ]  # fmt: skip


def _invoke(spec: RunSpec, project: Path, workdir: Path, remote: str) -> Any:
    """The spec's command. Returns dbt's result of it."""
    from dbt.cli.main import dbtRunner

    profiles_dir = workdir / "profiles"
    profiles_dir.mkdir()
    (profiles_dir / "profiles.yml").write_text(json.dumps(profiles(spec, remote)), encoding="utf-8")
    profile = ["--profiles-dir", str(profiles_dir), "--profile", PROFILE, "--target", TARGET]
    return dbtRunner().invoke([*spec.dbt_args(), *_options(project, workdir), *profile])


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
    text = with_access(" ".join(str(value).split()))
    return text[:500] if text else None
