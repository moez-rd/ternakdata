from typing import Any

from control_plane.ingestions.models import Ingestion
from control_plane.ports import StorageKeys
from control_plane.runs.environment import RunEnvironment
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import logical_path, object_key


def ingestion_spec(
    ingestion: Ingestion,
    secret: str | None,
    environment: RunEnvironment,
    target: dict[str, Any],
    source_volume: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The dlt runner's RunSpec (runners/dlt/src/dlt_runner/spec.py) for one run, with the
    connection's `secret`, the `target` of table_target or volume_target, and for a volume
    source the `source_volume` of volume_source. Holds secrets."""
    connection = ingestion.connection
    return {
        "ingestion": ingestion.runner_name,
        "kind": ingestion.source_kind,
        "settings": connection.settings if connection is not None else {},
        "secret": secret,
        "source": ingestion.source,
        "source_volume": source_volume,
        "allow_private": environment.allow_private_sources,
        "target": target,
    }


def volume_source(
    volume: Volume, environment: RunEnvironment, catalog_auth: dict[str, Any]
) -> dict[str, Any]:
    """The volume an ingestion reads files of. No storage key: the runner has each request
    signed by the volume signer with the reader `catalog_auth` of the volume's catalog."""
    catalog = volume.catalog
    return {
        "endpoint": environment.storage_endpoint,
        "region": environment.storage_region,
        "bucket": catalog.bucket,
        # Keys of its files start with it.
        "prefix": object_key(volume.id, ""),
        # The same as people name it, for _file_path and messages.
        "path": logical_path(catalog.slug, volume.namespace, volume.name, ""),
        "signer_uri": environment.volume_signer_uri,
        "auth": catalog_auth,
    }


def table_target(
    ingestion: Ingestion,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any],
    storage_keys: StorageKeys,
) -> dict[str, Any]:
    """Tables of the ingestion's namespace, with the catalog's `catalog_auth` and
    `storage_keys` limited to the namespace, for dlt's own files."""
    catalog = ingestion.catalog
    return {
        "kind": "tables",
        "catalog_uri": environment.catalog_uri,
        # Lakekeeper finds a warehouse by its project and name.
        "warehouse": f"{catalog.project_id}/{catalog.slug}",
        "namespace": ingestion.namespace,
        "bucket": catalog.bucket,
        "auth": catalog_auth,
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": storage_keys.access_key,
            "secret_key": storage_keys.secret_key,
            "session_token": storage_keys.session_token,
        },
    }


def volume_target(
    ingestion: Ingestion, environment: RunEnvironment, catalog_auth: dict[str, Any]
) -> dict[str, Any]:
    """The ingestion's folder of its volume. No storage key: the runner has each request
    signed by the volume signer with the catalog's writer `catalog_auth`."""
    volume = ingestion.volume
    if volume is None:
        raise ValueError(f"{ingestion.label} writes tables, not files")
    catalog = ingestion.catalog
    return {
        "kind": "volume",
        "endpoint": environment.storage_endpoint,
        "region": environment.storage_region,
        "bucket": catalog.bucket,
        # Keys of the copies start with it; each item's files go in a folder of its name.
        "prefix": object_key(volume.id, ingestion.folder),
        # For logs and errors: where the files go, as people name it.
        "path": logical_path(catalog.slug, volume.namespace, volume.name, ingestion.folder),
        "signer_uri": environment.volume_signer_uri,
        "auth": catalog_auth,
    }
