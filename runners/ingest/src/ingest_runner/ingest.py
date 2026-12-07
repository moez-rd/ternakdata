"""Copies PostgreSQL tables into Iceberg tables with dlt, through the Iceberg REST catalog."""

import tempfile
from typing import Any

import dlt
import s3fs
from dlt.common.pipeline import LoadInfo
from dlt.sources.sql_database import sql_database
from sqlalchemy import URL, create_engine

from ingest_runner.spec import PostgresSource, RunSpec, TableResult, TableSpec, Target

# pyiceberg gives every table its own request signer (remote signing), but fsspec hands
# every table in the process the same cached S3FileSystem, so the last table's signer
# would sign the requests of all of them, and the storage refuses those.
s3fs.S3FileSystem.cachable = False

# Seconds to wait for the source database to answer a connection.
CONNECT_TIMEOUT = 10


def ingest(spec: RunSpec) -> list[TableResult]:
    """Runs the pipeline once. Raises when it fails, with dlt's exception."""
    _configure_dlt(spec.target)
    source = sql_database(
        credentials=create_engine(_postgres_url(spec.source)),
        schema=spec.source.db_schema,
        table_names=[table.name for table in spec.tables],
        backend="pyarrow",
    )
    for table in spec.tables:
        source.resources[table.name].apply_hints(**_hints(table))

    destination = dlt.destinations.filesystem(
        bucket_url=f"s3://{spec.target.bucket}",
        credentials={
            "aws_access_key_id": spec.storage.access_key,
            "aws_secret_access_key": spec.storage.secret_key.get_secret_value(),
            "endpoint_url": spec.storage.endpoint,
            "region_name": spec.storage.region,
        },
    )
    # A fresh working directory every run: dlt restores the pipeline's state (its
    # cursors) from the target, so nothing needs to survive the process.
    with tempfile.TemporaryDirectory(prefix="ternakdata-run-") as work_dir:
        pipeline = dlt.pipeline(
            pipeline_name=spec.pipeline,
            destination=destination,
            dataset_name=spec.target.namespace,
            pipelines_dir=work_dir,
        )
        info = pipeline.run(source, table_format="iceberg", **_refresh(spec))
        return _rows(spec.tables, pipeline, info)


def _configure_dlt(target: Target) -> None:
    # One run per process, so configuring dlt globally is configuring this run.
    # No usage reports to dltHub from a self-hosted platform.
    dlt.config["runtime.dlthub_telemetry"] = False
    catalog: dict[str, Any] = {
        "type": "rest",
        "uri": target.catalog_uri,
        "warehouse": target.warehouse,
        # The object storage has no STS: the catalog server signs every file request.
        "header.X-Iceberg-Access-Delegation": "remote-signing",
    }
    if target.auth is not None:
        catalog |= {
            "credential": f"{target.auth.client_id}:{target.auth.client_secret.get_secret_value()}",
            "oauth2-server-uri": target.auth.token_url,
        }
        if target.auth.scope:
            catalog["scope"] = target.auth.scope
    dlt.secrets["iceberg_catalog.iceberg_catalog_type"] = "rest"
    dlt.secrets["iceberg_catalog.iceberg_catalog_config"] = catalog


def _refresh(spec: RunSpec) -> dict[str, Any]:
    """How dlt starts the tables over, as pipeline.run takes it. drop_data empties the
    tables being loaded and resets their cursors, but keeps the tables, their schema and
    their history (Iceberg snapshots)."""
    return {"refresh": "drop_data"} if spec.full_refresh else {}


def _postgres_url(source: PostgresSource) -> URL:
    # URL.create escapes the password, whatever characters it holds.
    return URL.create(
        "postgresql+psycopg",
        username=source.user,
        password=source.password.get_secret_value(),
        host=source.host,
        port=source.port,
        database=source.database,
        # A wrong host fails in seconds, rather than after the driver's own long wait.
        query={"sslmode": source.sslmode, "connect_timeout": str(CONNECT_TIMEOUT)},
    )


def _hints(table: TableSpec) -> dict[str, Any]:
    hints: dict[str, Any] = {}
    if table.primary_key:
        hints["primary_key"] = table.primary_key
    if table.cursor is not None:
        hints["incremental"] = dlt.sources.incremental(table.cursor)
    if table.mode == "merge":
        hints["write_disposition"] = {"disposition": "merge", "strategy": "upsert"}
    else:
        hints["write_disposition"] = table.mode
    return hints


def _rows(tables: list[TableSpec], pipeline: dlt.Pipeline, info: LoadInfo) -> list[TableResult]:
    info.raise_on_failed_jobs()
    trace = pipeline.last_trace
    counts = trace.last_normalize_info.row_counts if trace and trace.last_normalize_info else {}
    return [TableResult(name=table.name, rows=counts.get(table.name, 0)) for table in tables]
