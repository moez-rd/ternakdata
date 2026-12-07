from dataclasses import dataclass, field

from control_plane.auth.oidc import OidcClient


@dataclass(frozen=True)
class RunEnvironment:
    """What runs reach, and how. The runners run beside the control plane; Spark, which
    the dbt runner drives, runs where the query engine does."""

    # The ingest runner writes to the catalog server and the object storage itself.
    catalog_uri: str
    storage_endpoint: str
    storage_region: str
    storage_access_key: str
    storage_secret_key: str = field(repr=False)
    # The dbt runner works through a Spark Connect server, which reaches the catalog
    # server at spark_catalog_uri.
    spark_remote: str = ""
    spark_catalog_uri: str = ""
    # Runs sign in to the catalog server as the control plane does: with its client
    # credentials. None without an IdP.
    oidc: OidcClient | None = None
    token_scope: str | None = None
    # The IdP's token endpoint as Spark reaches it. None: the one the IdP announces.
    spark_token_url: str | None = None
    # Whether the ingest runner may call private addresses for REST API sources.
    allow_private_sources: bool = False
