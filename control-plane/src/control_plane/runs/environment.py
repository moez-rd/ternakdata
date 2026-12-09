from dataclasses import dataclass, field

from control_plane.auth.oidc import OidcClient


@dataclass(frozen=True)
class RunEnvironment:
    """What runs reach, and how. Both the runners (in the orchestrator container) and
    Spark run inside compose."""

    # Lakekeeper's Iceberg REST catalog endpoint, for the ingest runner and Spark.
    catalog_uri: str
    storage_endpoint: str
    storage_region: str
    storage_access_key: str
    storage_secret_key: str = field(repr=False)
    # Spark Connect, as the dbt runner reaches it.
    spark_remote: str = ""
    # Runs sign in to the catalog server as the control plane does: with its client
    # credentials. None without an IdP.
    oidc: OidcClient | None = None
    token_scope: str | None = None
    # The IdP's token endpoint as the runners and Spark reach it. None: the one the
    # IdP announces.
    token_url: str | None = None
    # Whether the ingest runner may call private addresses for REST API sources.
    allow_private_sources: bool = False
