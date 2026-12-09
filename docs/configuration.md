# Configuration

`bun run setup-env` creates and syncs the `.env` files from their `.env.example` templates,
filling empty secrets with random 256-bit `base64url` values and deriving connection URLs
from the root `.env`.

```sh
bun run setup-env            # create or update .env files without overwriting secrets
bun run setup-env --check    # verify every .env is complete (exits 1 if not)
bun run setup-env --force    # regenerate all .env files and secrets (requires docker compose down -v)
```

## Root `.env` (Docker Compose & orchestrator)

Read by `compose.yaml` (and used by `setup-env` to derive `control-plane/.env` and
`orchestrator/.env`).

| Variable | Default | Description |
|---|---|---|
| `POSTGRES_USER` | `postgres` | PostgreSQL superuser for container initialization only |
| `POSTGRES_PASSWORD` | *(generated)* | PostgreSQL superuser password |
| `POSTGRES_PORT` | `5432` | Host port bound on `127.0.0.1` for PostgreSQL |
| `LAKEKEEPER_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `lakekeeper` |
| `CONTROL_PLANE_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `ternakdata` |
| `LAKEKEEPER_PORT` | `8181` | Host port bound on `127.0.0.1` for Lakekeeper |
| `LAKEKEEPER_ENCRYPTION_KEY` | *(generated)* | Encrypts storage credentials in Lakekeeper's database |
| `RUSTFS_PORT` | `9000` | Host port bound on `127.0.0.1` for RustFS S3 API |
| `RUSTFS_CONSOLE_PORT` | `9001` | Host port bound on `127.0.0.1` for RustFS web console |
| `RUSTFS_ACCESS_KEY` | `ternakdata` | RustFS root access key |
| `RUSTFS_SECRET_KEY` | *(generated)* | RustFS root secret key |
| `SPARK_CONNECT_PORT` | `15002` | Host port bound on `127.0.0.1` for Spark Connect |
| `INTERNAL_TOKEN` | *(generated)* | Shared secret authenticating the orchestrator to `/internal/v1` |
| `CONTROL_PLANE_URL` | `http://host.docker.internal:8000` | How the orchestrator container reaches the control plane |
| `MAX_CONCURRENT_RUNS` | `4` | Maximum simultaneous runs on one orchestrator replica |
| `RUN_TIMEOUT_SECONDS` | `3600` | Maximum duration (seconds) of a single run before it is stopped |
| `ORCHESTRATOR_LOG` | `info` | `tracing` log filter (`RUST_LOG`) for the orchestrator container |

::: tip PostgreSQL volume passwords
PostgreSQL applies `*_PASSWORD` values only when the `postgres-data` volume is first
initialized. After `bun run setup-env --force`, wipe volumes with `docker compose down -v`.
:::

## Control plane (`control-plane/.env`)

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | *(derived)* | Async SQLAlchemy URL (`postgresql+asyncpg://ternakdata:…`) |
| `LAKEKEEPER_URL` | *(derived)* | Lakekeeper URL as the control plane reaches it |
| `LAKEKEEPER_URL_INTERNAL` | `http://lakekeeper:8181` | Lakekeeper URL as Spark and runners reach it inside compose |
| `S3_ENDPOINT` | *(derived)* | RustFS S3 endpoint as the control plane reaches it |
| `S3_ENDPOINT_INTERNAL` | `http://rustfs:9000` | RustFS S3 endpoint as Lakekeeper, Spark and runners reach it |
| `S3_REGION` | `us-east-1` | S3 region name |
| `S3_ACCESS_KEY`, `S3_SECRET_KEY` | *(derived)* | Object storage credentials |
| `SPARK_CONNECT_URL` | *(derived)* | Spark Connect URL (`sc://…`) for control plane queries and endpoints |
| `SPARK_CONNECT_URL_INTERNAL` | `sc://spark-connect:15002` | Spark Connect URL as the dbt runner reaches it inside compose |
| `QUERY_TIMEOUT` | `PT2M` | ISO 8601 duration limit per SQL query or endpoint call |
| `SECRETS_ENCRYPTION_KEY` | *(generated)* | Key encrypting saved connection passwords and Git tokens |
| `INTERNAL_TOKEN` | *(derived)* | Shared secret expected on `/internal/v1` (`None` disables runs) |
| `ALLOW_LOCAL_REPOSITORIES` | `false` | Allow `file://` Git URLs on transformations (development only) |
| `ALLOW_PRIVATE_SOURCES` | `false` (`true` in `.env.example`) | Allow REST API connections to call loopback/private IPs (development only) |
| `CONSOLE_DIR` | *(unset)* | Path to built console (`../console/dist`) to serve under `/console` on port `:8000` |
| `OIDC_ISSUER` | *(unset)* | OIDC issuer URL; unset turns authentication off |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | *(unset)* | Control plane OIDC confidential client credentials |
| `OIDC_AUDIENCE` | *(unset)* | Required `aud` claim on API and MCP bearer tokens (must differ from `OIDC_CLIENT_ID`) |
| `OIDC_SCOPES` | `openid profile email` | OIDC scopes requested at browser login |
| `OIDC_GROUPS_CLAIM` | `groups` | Claim listing a user's group names |
| `LAKEKEEPER_TOKEN_SCOPE` | *(unset)* | Optional OAuth2 scope when requesting the control plane's own Lakekeeper token |
| `OIDC_TOKEN_URL_INTERNAL` | *(unset)* | Compose-internal IdP token URL for Spark and runners |
| `SESSION_LIFETIME` | `PT8H` | Browser session lifetime (ISO 8601 duration) |
| `PLATFORM_ADMINS` | `""` | Comma-separated verified emails promoted to platform admin on first login |

## Host orchestrator (`orchestrator/.env`)

Used only when stopping the `orchestrator` container and running `bun run orchestrator:dev`
(`cargo run`) directly on the host during development.

| Variable | Default | Description |
|---|---|---|
| `DATABASE_URL` | *(derived)* | PostgreSQL connection URL (`postgres://ternakdata:…`) |
| `CONTROL_PLANE_URL` | `http://127.0.0.1:8000` | Control plane base URL |
| `INTERNAL_TOKEN` | *(derived)* | Shared internal API token |
| `INGEST_RUNNER_COMMAND` | `uv --directory ../runners/ingest run --frozen ingest-runner` | Command and arguments to spawn the ingest runner |
| `DBT_RUNNER_COMMAND` | `uv --directory ../runners/dbt run --frozen dbt-runner` | Command and arguments to spawn the dbt runner |
| `MAX_CONCURRENT_RUNS` | `4` | Maximum simultaneous runs |
| `RUN_TIMEOUT_SECONDS` | `3600` | Per-run timeout in seconds |
| `RUST_LOG` | `info` | `tracing` log filter |
