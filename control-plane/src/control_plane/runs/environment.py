from dataclasses import dataclass, field
from datetime import timedelta


@dataclass(frozen=True)
class RunEnvironment:
    """What runs reach, and how. Both the runners (in the orchestrator container) and
    Spark run inside compose."""

    # Lakekeeper's Iceberg REST catalog endpoint, for the dlt runner and Spark.
    catalog_uri: str
    storage_endpoint: str
    storage_region: str
    storage_access_key: str
    storage_secret_key: str = field(repr=False)
    # Spark Connect, as the dbt runner reaches it.
    spark_remote: str = ""
    # How long a run token lasts before it must be renewed.
    run_token_lifetime: timedelta = timedelta(minutes=10)
    # Whether the dlt runner may call private addresses for REST API sources.
    allow_private_sources: bool = False
