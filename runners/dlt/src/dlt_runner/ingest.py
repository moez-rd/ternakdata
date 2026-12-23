"""Copies a source into Iceberg tables with dlt, through the Iceberg REST catalog. The
connector of the spec's kind reads the source; for a volume source, volume_source; for
Python, the dlt source the code gives (dlt_runner.code)."""

import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any

import dlt
import s3fs
from dlt.common.pipeline import LoadInfo
from dlt.common.schema.utils import normalize_schema_name
from dlt.sources import DltSource
from pyiceberg.catalog import AVAILABLE_CATALOGS, CatalogType

from dlt_runner.catalog import RunCatalog
from dlt_runner.spec import PythonRunSpec, RunSpec, TableResult, TableTarget
from dlt_runner.tokens import RunToken, RunTokenAuth, renewing
from ternakdata_connectors.base import Options
from ternakdata_connectors.registry import connector
from ternakdata_connectors.volume import VolumeSource

# pyiceberg gives every table its own request signer (remote signing), but fsspec hands
# every table in the process the same cached S3FileSystem, so the last table's signer
# would sign the requests of all of them, and the storage refuses those.
s3fs.S3FileSystem.cachable = False


def ingest(spec: RunSpec) -> list[TableResult]:
    """Runs the ingestion once. Raises when it fails, with dlt's exception."""
    with renewing(spec.auth) as token, _source(spec, token) as source:
        return _ingest(spec, source)


@contextmanager
def _source(spec: RunSpec, token: RunToken) -> Generator[DltSource]:
    """The dlt source that reads the spec's source, while the run lasts."""
    if isinstance(spec, PythonRunSpec):
        # Imported here: only Python ingestions run code.
        from dlt_runner.code import code_source

        with code_source(spec) as source:
            yield source
        return
    if spec.source_volume is None:
        secret = spec.secret.get_secret_value() if spec.secret is not None else None
        options = Options(allow_private=spec.allow_private)
        yield connector(spec.kind).read_source(spec.settings, secret, spec.source, options)
        return
    # Imported here: only volume sources need them.
    from dlt_runner.volume import signed_file_system
    from dlt_runner.volume_source import volume_source

    assert isinstance(spec.source, VolumeSource)
    files = signed_file_system(spec.source_volume, token)
    yield volume_source(spec.source, spec.source_volume, files)


def _ingest(spec: RunSpec, source: DltSource) -> list[TableResult]:
    target = spec.target
    assert isinstance(target, TableTarget)
    _configure_dlt(target)
    # dlt keeps one schema per name in the namespace, named after the source by default.
    # Two ingestions of one kind into a namespace would share it, and a full refresh of
    # one would empty only the tables the other loaded last.
    source = source.clone(with_name=normalize_schema_name(spec.ingestion))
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
    return load(spec, source, destination, target.namespace, table_format="iceberg")


def load(
    spec: RunSpec, source: DltSource, destination: Any, dataset: str, **options: Any
) -> list[TableResult]:
    """Runs the pipeline of the spec's ingestion once, into `destination`."""
    # A fresh working directory every run: dlt restores the pipeline's state (its
    # cursors) from the destination, so nothing needs to survive the process.
    with tempfile.TemporaryDirectory(prefix="ternakdata-run-") as work_dir:
        pipeline = dlt.pipeline(
            pipeline_name=spec.ingestion,
            destination=destination,
            dataset_name=dataset,
            pipelines_dir=work_dir,
        )
        info = pipeline.run(source, **options, **refresh(spec))
        return _rows(spec, pipeline, info)


def _configure_dlt(target: TableTarget) -> None:
    # One run per process, so configuring dlt globally is configuring this run.
    # No usage reports to dltHub from a self-hosted platform.
    dlt.config["runtime.dlthub_telemetry"] = False
    AVAILABLE_CATALOGS[CatalogType.REST] = lambda name, conf: RunCatalog(name, **conf)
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


def _rows(spec: RunSpec, pipeline: dlt.Pipeline, info: LoadInfo) -> list[TableResult]:
    info.raise_on_failed_jobs()
    trace = pipeline.last_trace
    counts = trace.last_normalize_info.row_counts if trace and trace.last_normalize_info else {}
    # Python code names its tables: those it loaded rows into, without dlt's own.
    names = (
        sorted(name for name in counts if not name.startswith("_dlt"))
        if isinstance(spec, PythonRunSpec)
        else spec.names
    )
    return [TableResult(name=name, rows=counts.get(name, 0)) for name in names]
