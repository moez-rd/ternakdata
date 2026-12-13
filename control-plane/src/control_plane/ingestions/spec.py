from typing import Any

from control_plane.ingestions.models import Ingestion
from control_plane.ports import StorageKeys
from control_plane.runs.environment import RunEnvironment


def ingestion_spec(
    ingestion: Ingestion,
    secret: str | None,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any],
    storage_keys: StorageKeys,
) -> dict[str, Any]:
    """The dlt runner's RunSpec (runners/dlt/src/dlt_runner/spec.py) for one run, with the
    connection's `secret`, the catalog's `catalog_auth` and `storage_keys` limited to the
    ingestion's namespace. Holds secrets."""
    catalog = ingestion.catalog
    connection = ingestion.connection
    return {
        "ingestion": ingestion.runner_name,
        "kind": connection.kind,
        "settings": connection.settings,
        "secret": secret,
        "source": ingestion.source,
        "allow_private": environment.allow_private_sources,
        "target": {
            "catalog_uri": environment.catalog_uri,
            # Lakekeeper finds a warehouse by its project and name.
            "warehouse": f"{catalog.project_id}/{catalog.slug}",
            "namespace": ingestion.namespace,
            "bucket": catalog.bucket,
            "auth": catalog_auth,
        },
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": storage_keys.access_key,
            "secret_key": storage_keys.secret_key,
            "session_token": storage_keys.session_token,
        },
    }
