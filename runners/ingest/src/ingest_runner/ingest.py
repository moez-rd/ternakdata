"""Copies a source into Iceberg tables with dlt, through the Iceberg REST catalog: the tables
of a PostgreSQL database (sql_database), or the resources of a REST API (rest_api)."""

import ipaddress
import socket
import tempfile
from typing import Any, assert_never
from urllib.parse import urlsplit

import dlt
import s3fs
from dlt.common.pipeline import LoadInfo
from dlt.sources import DltSource
from dlt.sources.helpers.requests import Client
from dlt.sources.rest_api import rest_api_source
from dlt.sources.sql_database import sql_database
from requests import PreparedRequest, Response, Session
from sqlalchemy import URL, create_engine

from ingest_runner.spec import (
    PLACEHOLDER,
    PostgresSource,
    RestApiSource,
    RestResource,
    RunSpec,
    TableResult,
    TableSpec,
    Target,
)

# pyiceberg gives every table its own request signer (remote signing), but fsspec hands
# every table in the process the same cached S3FileSystem, so the last table's signer
# would sign the requests of all of them, and the storage refuses those.
s3fs.S3FileSystem.cachable = False

# Seconds to wait for the source database to answer a connection.
CONNECT_TIMEOUT = 10


class PrivateAddressError(Exception):
    """A REST API request was about to go to a private address, which the spec forbids."""


def ingest(spec: RunSpec) -> list[TableResult]:
    """Runs the ingestion once. Raises when it fails, with dlt's exception."""
    _configure_dlt(spec.target)
    match spec.source:
        case PostgresSource():
            source = _postgres_source(spec.source)
        case RestApiSource():
            source = _rest_api_source(spec.source)
        case _:
            assert_never(spec.source)
    if spec.select is not None:
        # A child resource still reads its parent; only the selected ones are loaded.
        source = source.with_resources(*spec.select)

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
            pipeline_name=spec.ingestion,
            destination=destination,
            dataset_name=spec.target.namespace,
            pipelines_dir=work_dir,
        )
        info = pipeline.run(source, table_format="iceberg", **_refresh(spec))
        return _rows(spec.names, pipeline, info)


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


# --- PostgreSQL ------------------------------------------------------------------------


def _postgres_source(source: PostgresSource) -> DltSource:
    dlt_source = sql_database(
        credentials=create_engine(_postgres_url(source)),
        schema=source.db_schema,
        table_names=source.names,
        backend="pyarrow",
    )
    for table in source.tables:
        dlt_source.resources[table.name].apply_hints(**_hints(table))
    return dlt_source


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
    hints["write_disposition"] = _write_disposition(table.mode)
    return hints


def _write_disposition(mode: str) -> Any:
    if mode == "merge":
        return {"disposition": "merge", "strategy": "upsert"}
    return mode


# --- REST APIs -------------------------------------------------------------------------


def _rest_api_source(source: RestApiSource) -> DltSource:
    session = guarded_session(source.allow_private)
    client: dict[str, Any] = {
        "base_url": source.base_url,
        "headers": dict(source.headers),
        "session": session,
    }
    auth = _auth(source, session)
    if auth is not None:
        client["auth"] = auth
    return rest_api_source(
        {"client": client, "resources": [_resource(r) for r in source.resources]},  # ty: ignore[invalid-argument-type]
        name="rest_api",
    )


def _auth(source: RestApiSource, session: Session) -> dict[str, Any] | None:
    """The auth as dlt's rest_api takes it."""
    auth = source.auth
    secret = source.secret.get_secret_value() if source.secret is not None else ""
    match auth.type:
        case "bearer":
            return {"type": "bearer", "token": secret}
        case "api_key":
            return {
                "type": "api_key",
                "name": auth.name,
                "api_key": secret,
                "location": auth.location,
            }
        case "basic":
            return {"type": "http_basic", "username": auth.username, "password": secret}
        case "oauth2_client_credentials":
            return {
                "type": "oauth2_client_credentials",
                "access_token_url": auth.token_url,
                "client_id": auth.client_id,
                "client_secret": secret,
                "access_token_request_data": {"scope": auth.scope} if auth.scope else {},
                "session": session,
            }
    return None


def _resource(resource: RestResource) -> dict[str, Any]:
    """A resource as dlt's rest_api takes it."""
    params: dict[str, Any] = dict(resource.params)
    if resource.cursor is not None:
        params[resource.cursor.param] = {
            "type": "incremental",
            "cursor_path": resource.cursor.field,
            "initial_value": resource.cursor.initial_value,
        }
    paginator = resource.paginator
    endpoint: dict[str, Any] = {
        # {orders.id} is ours; dlt writes {resources.orders.id}.
        "path": PLACEHOLDER.sub(lambda m: "{resources." + m.group(1) + "}", resource.path),
        "params": params,
        "paginator": "auto" if paginator.type == "auto" else paginator.model_dump(),
    }
    if resource.data_selector is not None:
        endpoint["data_selector"] = resource.data_selector
    config: dict[str, Any] = {
        "name": resource.name,
        "endpoint": endpoint,
        "write_disposition": _write_disposition(resource.mode),
        "max_table_nesting": resource.max_nesting,
    }
    if resource.primary_key:
        config["primary_key"] = resource.primary_key
    if resource.parent is not None:
        # Ties each row to its parent's, as the column _<parent>_<field>: dlt keeps none of
        # the parent's fields otherwise.
        config["include_from_parent"] = [resource.parent[1]]
    return config


def guarded_session(allow_private: bool) -> Session:
    """dlt's session (retries on 429 and 5xx, Retry-After), checking every request first,
    redirects and next-page links included: none may go to a private address unless allowed."""
    session = Client(raise_for_status=False).session
    if allow_private:
        return session
    send = session.send

    def checked_send(request: PreparedRequest, **kwargs: Any) -> Response:
        check_public(urlsplit(request.url or "").hostname or "")
        return send(request, **kwargs)

    session.send = checked_send
    return session


def check_public(host: str) -> None:
    """Raises PrivateAddressError unless every address of `host` is a public one."""
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        infos = socket.getaddrinfo(host, None)
        addresses = [ipaddress.ip_address(info[4][0]) for info in infos]
    for address in addresses:
        if not address.is_global:
            raise PrivateAddressError(
                f"{host} is at a private address ({address}). Ternakdata calls only public "
                "ones, unless ALLOW_PRIVATE_SOURCES is set"
            )


def _rows(names: list[str], pipeline: dlt.Pipeline, info: LoadInfo) -> list[TableResult]:
    info.raise_on_failed_jobs()
    trace = pipeline.last_trace
    counts = trace.last_normalize_info.row_counts if trace and trace.last_normalize_info else {}
    return [TableResult(name=name, rows=counts.get(name, 0)) for name in names]
