"""Copies a source into Iceberg tables with dlt, through the Iceberg REST catalog. The
connector of the spec's kind reads the source."""

import tempfile
from typing import Any

import dlt
import s3fs
from dlt.common.pipeline import LoadInfo

from dlt_runner.spec import RunSpec, TableResult, TableTarget
from dlt_runner.tokens import RunTokenAuth, renewing
from ternakdata_connectors.base import Options
from ternakdata_connectors.registry import connector

# pyiceberg gives every table its own request signer (remote signing), but fsspec hands
# every table in the process the same cached S3FileSystem, so the last table's signer
# would sign the requests of all of them, and the storage refuses those.
s3fs.S3FileSystem.cachable = False


def ingest(spec: RunSpec) -> list[TableResult]:
    """Runs the ingestion once. Raises when it fails, with dlt's exception."""
    with renewing(spec.target.auth):
        return _ingest(spec)


def _ingest(spec: RunSpec) -> list[TableResult]:
    target = spec.target
    assert isinstance(target, TableTarget)
    _configure_dlt(target)
    secret = spec.secret.get_secret_value() if spec.secret is not None else None
    source = connector(spec.kind).read(
        spec.settings, secret, spec.source, Options(allow_private=spec.allow_private)
    )
    if spec.select is not None:
        # A child resource still reads its parent; only the selected ones are loaded.
        source = source.with_resources(*spec.select)

    storage = target.storage
    destination = dlt.destinations.filesystem(
        bucket_url=f"s3://{target.bucket}",
        credentials={
            "aws_access_key_id": storage.access_key,
            "aws_secret_access_key": storage.secret_key.get_secret_value(),
            "aws_session_token": storage.session_token.get_secret_value(),
            "endpoint_url": storage.endpoint,
            "region_name": storage.region,
        },
    )
    # A fresh working directory every run: dlt restores the pipeline's state (its
    # cursors) from the target, so nothing needs to survive the process.
    with tempfile.TemporaryDirectory(prefix="ternakdata-run-") as work_dir:
        pipeline = dlt.pipeline(
            pipeline_name=spec.ingestion,
            destination=destination,
            dataset_name=target.namespace,
            pipelines_dir=work_dir,
        )
        info = pipeline.run(source, table_format="iceberg", **refresh(spec))
        return _rows(spec.names, pipeline, info)


def _configure_dlt(target: TableTarget) -> None:
    # One run per process, so configuring dlt globally is configuring this run.
    # No usage reports to dltHub from a self-hosted platform.
    dlt.config["runtime.dlthub_telemetry"] = False
    dlt.secrets["iceberg_catalog.iceberg_catalog_type"] = "rest"
    dlt.secrets["iceberg_catalog.iceberg_catalog_config"] = catalog_config(target)


def catalog_config(target: TableTarget) -> dict[str, Any]:
    """PyIceberg's REST catalog config for the target."""
    return {
        "type": "rest",
        "uri": target.catalog_uri,
        "warehouse": target.warehouse,
        # The object storage has no STS: the catalog server signs every file request.
        "header.X-Iceberg-Access-Delegation": "remote-signing",
        # The renewed run token, for the catalog and for the requests it signs.
        "auth": {"type": "custom", "impl": f"{RunTokenAuth.__module__}.RunTokenAuth"},
    }


def refresh(spec: RunSpec) -> dict[str, Any]:
    """How dlt starts the tables over, as pipeline.run takes it. drop_data empties the
    tables being loaded and resets their cursors, but keeps the tables, their schema and
    their history (Iceberg snapshots)."""
    return {"refresh": "drop_data"} if spec.full_refresh else {}


def _rows(names: list[str], pipeline: dlt.Pipeline, info: LoadInfo) -> list[TableResult]:
    info.raise_on_failed_jobs()
    trace = pipeline.last_trace
    counts = trace.last_normalize_info.row_counts if trace and trace.last_normalize_info else {}
    return [TableResult(name=name, rows=counts.get(name, 0)) for name in names]
