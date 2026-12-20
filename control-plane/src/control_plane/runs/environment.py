from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class RunEnvironment:
    """What runs reach, and how. Each run runs in a container of its own, on a network
    with the control plane, Lakekeeper and the object storage (compose.yaml)."""

    # Lakekeeper's Iceberg REST catalog endpoint, for the dlt runner and the run's Spark.
    catalog_uri: str
    storage_endpoint: str
    storage_region: str
    # The volume signer (volumes/signer_router.py), as runs reach the control plane.
    volume_signer_uri: str
    # Where runs keep their output (runs/outputs_router.py), as they reach it.
    run_output_uri: str
    # How long a run's storage keys last: as long as a run may (RUN_TIMEOUT_SECONDS).
    storage_key_lifetime: timedelta = timedelta(hours=1)
    # How long a run token lasts before it must be renewed.
    run_token_lifetime: timedelta = timedelta(minutes=10)
    # Whether the dlt runner may call private addresses for REST API sources.
    allow_private_sources: bool = False
