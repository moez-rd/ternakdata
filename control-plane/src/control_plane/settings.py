from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Self

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from control_plane.auth.oidc import OidcConfig


class Settings(BaseSettings):
    """Control plane configuration, read from environment variables and `.env`."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    lakekeeper_url: str

    # Object storage (RustFS). The control plane creates and deletes buckets here.
    s3_endpoint: str
    # The same storage as the catalog server and query engines reach it. Differs from
    # s3_endpoint when they run inside compose and the control plane on the host.
    s3_endpoint_internal: str
    s3_region: str = "us-east-1"
    s3_access_key: str
    s3_secret_key: SecretStr

    # The query engine: a Spark Connect server (sc://host:port).
    spark_connect_url: str
    # Lakekeeper as the query engine reaches it: by its service name inside compose.
    lakekeeper_url_internal: str
    # How long one query may run before it is stopped.
    query_timeout: timedelta = timedelta(minutes=2)

    # Encrypts the secrets kept for users, such as connection passwords. A long random
    # string. Changing it makes every saved password unreadable: enter them again.
    secrets_encryption_key: SecretStr

    # How to start the runners (the repository's runners/ projects), one process per run:
    # a command and its arguments, separated by spaces. Relative paths start from the
    # directory the control plane runs in.
    # The ingest runner, for pipelines, reaches the catalog server at LAKEKEEPER_URL and
    # the object storage at S3_ENDPOINT, as the control plane does.
    ingest_runner_command: Annotated[list[str], NoDecode] = [
        "uv",
        "--directory",
        "../runners/ingest",
        "run",
        "--frozen",
        "ingest-runner",
    ]
    # The dbt runner, for transformations, needs git. It works through the Spark Connect
    # server at SPARK_CONNECT_URL, which reaches the catalog server at
    # LAKEKEEPER_URL_INTERNAL and the IdP at OIDC_TOKEN_URL_INTERNAL.
    dbt_runner_command: Annotated[list[str], NoDecode] = [
        "uv",
        "--directory",
        "../runners/dbt",
        "run",
        "--frozen",
        "dbt-runner",
    ]
    # Whether transformations may clone file:// repositories, from the control plane's
    # own disk. For development only: any project owner could read local repositories.
    allow_local_repositories: bool = False
    # How long one run may take before it is stopped.
    run_timeout: timedelta = timedelta(hours=1)

    # The built console (console-web/dist) to serve under /console, on the API's port.
    # Unset: the API runs alone, as in development, where Vite serves the console.
    console_dir: Path | None = None

    # Login through an OpenID Connect identity provider (IdP). Unset: authentication is
    # off and every caller is the same local user. See examples/idp-keycloak.
    oidc_issuer: str | None = None
    oidc_client_id: str | None = None
    oidc_client_secret: SecretStr | None = None
    # The `aud` that bearer tokens for the API and MCP server must carry.
    oidc_audience: str | None = None
    oidc_scopes: str = "openid profile email"
    # The claim that lists a user's groups. The IdP must be set up to add it.
    oidc_groups_claim: str = "groups"
    # Scope for the control plane's own token to Lakekeeper, when the IdP needs one
    # (Entra ID does: api://<lakekeeper app>/.default). Keycloak needs none.
    lakekeeper_token_scope: str | None = None
    # The IdP's token endpoint as Spark reaches it, for transformations: Spark gets its own
    # tokens for the catalog server. Unset: the endpoint the IdP announces, which Spark
    # cannot reach when that is a localhost URL and Spark runs inside compose.
    oidc_token_url_internal: str | None = None
    # How long a console login lasts, independent of the IdP's own session.
    session_lifetime: timedelta = timedelta(hours=8)
    # Emails, comma-separated, of people who become platform admins when they log in,
    # if the IdP has verified the address. How the first admin gets in; more can be
    # made in the console. Removing an email here does not take the role away.
    platform_admins: Annotated[list[str], NoDecode] = []

    @field_validator("ingest_runner_command", "dbt_runner_command", mode="before")
    @classmethod
    def _split_command(cls, value: object) -> object:
        return value.split() if isinstance(value, str) else value

    @field_validator("platform_admins", mode="before")
    @classmethod
    def _split_emails(cls, value: object) -> object:
        if isinstance(value, str):
            return [email.strip().lower() for email in value.split(",") if email.strip()]
        return value

    @model_validator(mode="after")
    def _check_oidc(self) -> Self:
        if self.oidc_issuer is None:
            return self
        missing = [
            name
            for name in ("oidc_client_id", "oidc_client_secret", "oidc_audience")
            if getattr(self, name) is None
        ]
        if missing:
            names = ", ".join(name.upper() for name in missing)
            raise ValueError(f"OIDC_ISSUER is set, so {names} must be set too")
        if self.oidc_audience == self.oidc_client_id:
            # An ID token's audience is the client: it would pass as an access token.
            raise ValueError("OIDC_AUDIENCE must differ from OIDC_CLIENT_ID")
        return self

    def oidc_config(self) -> OidcConfig | None:
        if (
            self.oidc_issuer is None
            or self.oidc_client_id is None
            or self.oidc_client_secret is None
            or self.oidc_audience is None
        ):
            return None
        return OidcConfig(
            issuer=self.oidc_issuer,
            client_id=self.oidc_client_id,
            client_secret=self.oidc_client_secret.get_secret_value(),
            audience=self.oidc_audience,
            scopes=self.oidc_scopes,
            groups_claim=self.oidc_groups_claim,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
