from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Self
from urllib.parse import quote

from pydantic import PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from control_plane.auth.oidc import OidcConfig

# The repository's root .env, the same one compose reads.
_ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


class Settings(BaseSettings):
    """Control plane configuration, from environment variables and the root `.env`.

    Compose gives the full addresses. On the host they are unset, and are built from the
    root .env's parts (passwords, ports) with host 127.0.0.1: see `_host_defaults`.
    """

    model_config = SettingsConfigDict(env_file=_ENV_FILE, extra="ignore")

    database_url: str
    lakekeeper_url: str

    # Object storage (RustFS). The control plane creates and deletes buckets here.
    s3_endpoint: str
    # Optional override for Lakekeeper, Spark and runners when the control plane runs on
    # the host instead of inside compose. Unset: uses s3_endpoint.
    s3_endpoint_internal: str | None = None
    s3_region: str = "us-east-1"
    s3_access_key: str
    s3_secret_key: SecretStr

    # The query engine: a Spark Connect server (sc://host:port).
    spark_connect_url: str
    # Optional overrides for Spark and runners when the control plane runs on the host.
    # Unset: uses spark_connect_url / lakekeeper_url.
    spark_connect_url_internal: str | None = None
    lakekeeper_url_internal: str | None = None
    # How long one query may run before it is stopped.
    query_timeout: timedelta = timedelta(minutes=2)

    # Encrypts the secrets kept for users (connection secrets and Git tokens) and the
    # issuer's signing keys. A long random string. Changing it makes every saved secret
    # unreadable (enter them again) and replaces the signing keys.
    secrets_encryption_key: SecretStr

    # The issuer of machine identities (`iss`): the control plane's URL as Lakekeeper,
    # Spark and the runners reach it. Lakekeeper's LAKEKEEPER__OPENID_PROVIDER_URI.
    issuer_url: str = "http://control-plane:8000"
    # How long a run token lasts. Runs renew theirs while they run.
    run_token_lifetime: timedelta = timedelta(minutes=10)
    # How long a run may last, the same as the orchestrator's. A run's storage keys last
    # this long, within the 15 minutes to 12 hours the object storage allows.
    run_timeout_seconds: PositiveInt = 3600

    # The secret the orchestrator signs in to the internal API with, to get the specs of
    # the runs it starts. A long random string, the same as the orchestrator's. Unset:
    # nothing can start runs.
    internal_token: SecretStr | None = None
    # Whether transformations may clone file:// repositories, from the runner's own disk.
    # For development only: any project owner could read local repositories.
    allow_local_repositories: bool = False
    # Whether REST API connections may call private addresses (loopback, private networks,
    # link-local), from the control plane (Test, Try) and the dlt runner. For development
    # only: any project owner could read internal services, such as the catalog server.
    allow_private_sources: bool = False

    # The built console (console/dist) to serve under /console, on the API's port.
    # Unset: the API runs alone, as in development, where Vite serves the console.
    console_dir: Path | None = None

    # Hostnames accepted on /mcp (DNS rebinding protection). Comma-separated.
    # Include the public hostname when running behind a reverse proxy.
    allowed_hosts: Annotated[list[str], NoDecode] = [
        "127.0.0.1",
        "localhost",
        "[::1]",
        "control-plane",
    ]

    # Login through an OpenID Connect identity provider (IdP). Unset: authentication is
    # off and every caller is the same local user. See examples/idp-keycloak.
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    oidc_scopes: str = "openid profile email"
    # The claim that lists a user's groups. The IdP must be set up to add it.
    oidc_groups_claim: str = "groups"
    # The IdP's base URL as the control plane reaches it (discovery, JWKS, token requests),
    # when OIDC_ISSUER is a localhost URL for the browser. Unset: uses OIDC_ISSUER.
    oidc_internal_url: str | None = None
    # How long a console login lasts, independent of the IdP's own session.
    session_lifetime: timedelta = timedelta(hours=8)
    # Emails, comma-separated, of people who become platform admins when they log in,
    # if the IdP has verified the address. How the first admin gets in; more can be
    # made in the console. Removing an email here does not take the role away.
    platform_admins: Annotated[list[str], NoDecode] = []

    # Parts of the root .env, read only to build the addresses above on the host.
    control_plane_db_password: SecretStr | None = None
    postgres_port: int = 5432
    lakekeeper_port: int = 8181
    rustfs_port: int = 9000
    rustfs_access_key: str | None = None
    rustfs_secret_key: SecretStr | None = None
    spark_connect_port: int = 15002

    @model_validator(mode="before")
    @classmethod
    def _host_defaults(cls, data: Any) -> Any:
        """Addresses for a control plane on the host, when they are unset.

        127.0.0.1, not localhost: compose binds IPv4 only, and on Windows `localhost`
        tries IPv6 first, which costs about 2 seconds per new database connection.
        Lakekeeper, Spark and the runners run in compose, so they reach the services
        by name (the *_internal settings).
        """
        if not isinstance(data, dict):
            return data
        given = {key: value for key, value in data.items() if value not in (None, "")}

        def part(key: str, default: object = "") -> str:
            return str(given.get(key, default))

        defaults = {
            "database_url": "postgresql+asyncpg://ternakdata:"
            f"{quote(part('control_plane_db_password'), safe='')}"
            f"@127.0.0.1:{part('postgres_port', 5432)}/ternakdata",
            "lakekeeper_url": f"http://127.0.0.1:{part('lakekeeper_port', 8181)}",
            "s3_endpoint": f"http://127.0.0.1:{part('rustfs_port', 9000)}",
            "s3_access_key": given.get("rustfs_access_key"),
            "s3_secret_key": given.get("rustfs_secret_key"),
            "spark_connect_url": f"sc://127.0.0.1:{part('spark_connect_port', 15002)}",
        }
        internal = {
            "lakekeeper_url": ("lakekeeper_url_internal", "http://lakekeeper:8181"),
            "s3_endpoint": ("s3_endpoint_internal", "http://rustfs:9000"),
            "spark_connect_url": ("spark_connect_url_internal", "sc://spark-connect:15002"),
        }
        filled = dict(data)
        for key, value in defaults.items():
            if key in given or value is None:
                continue
            filled[key] = value
            if key in internal:
                internal_key, internal_value = internal[key]
                filled.setdefault(internal_key, internal_value)
        return filled

    @field_validator("platform_admins", mode="before")
    @classmethod
    def _split_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [email.strip().lower() for email in value.split(",") if email.strip()]
        return value

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _split_hosts(cls, value: object) -> object:
        if isinstance(value, str):
            return [host.strip().lower() for host in value.split(",") if host.strip()]
        return value

    @field_validator(
        "s3_endpoint_internal",
        "spark_connect_url_internal",
        "lakekeeper_url_internal",
        "oidc_issuer",
        "oidc_client_id",
        "oidc_client_secret",
        "oidc_internal_url",
        "console_dir",
        mode="before",
    )
    @classmethod
    def _empty_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def _check_run_token_lifetime(self) -> Self:
        if not timedelta(minutes=1) <= self.run_token_lifetime <= timedelta(hours=1):
            raise ValueError("RUN_TOKEN_LIFETIME must be between PT1M and PT1H")
        return self

    @model_validator(mode="after")
    def _check_oidc(self) -> Self:
        if self.oidc_issuer is None:
            return self
        missing = [
            name for name in ("oidc_client_id", "oidc_client_secret") if getattr(self, name) is None
        ]
        if missing:
            names = ", ".join(name.upper() for name in missing)
            raise ValueError(f"OIDC_ISSUER is set, so {names} must be set too")
        return self

    def oidc_config(self) -> OidcConfig | None:
        if (
            self.oidc_issuer is None
            or self.oidc_client_id is None
            or self.oidc_client_secret is None
        ):
            return None
        return OidcConfig(
            issuer=self.oidc_issuer,
            client_id=self.oidc_client_id,
            client_secret=self.oidc_client_secret.get_secret_value(),
            scopes=self.oidc_scopes,
            groups_claim=self.oidc_groups_claim,
            internal_url=self.oidc_internal_url,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
