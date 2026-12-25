# Configuration

Ternakdata reads its configuration from `.env`, beside `compose.yaml`. The setup-env
script creates it from `.env.example`: each `change-me-…` value gets 32 random bytes in hex,
keys missing from `.env` are added, and other values are kept. It never prints a secret.

| Shell | Command |
|---|---|
| sh (Linux, macOS) | `sh scripts/setup-env.sh [--check \| --force] [folder]` |
| PowerShell (Windows) | `powershell -File scripts/setup-env.ps1 [--check \| --force] [folder]` |

`folder` defaults to the current one. `--check` changes nothing and exits 1 while `.env` is
missing, lacks a key or holds a placeholder. `--force` recreates `.env` with new secrets.

:::tip[PostgreSQL volume passwords]
PostgreSQL applies `*_PASSWORD` values only when the `postgres-data` volume is first
initialized. After `--force`, wipe volumes with `docker compose down -v`.
:::

## Ternakdata version

Each image knows the **Ternakdata version** it was built as, in its environment variable
`TERNAKDATA_VERSION`:

| Version | The image was |
|---|---|
| `sha-<commit>` | Published: this is also its tag in the registry |
| `local-<commit>` | Built locally with `bun run build`. Ends in `-dirty` when the clone had uncommitted changes |
| `local` | Built locally, commit not known |

A platform admin sees the running control plane's at `GET /api/v1/version`. For any service:

```sh
docker compose exec control-plane printenv TERNAKDATA_VERSION
```

`latest` moves with every new version. To stay on one, set `TERNAKDATA_IMAGE_TAG` in `.env` to
its `sha-<commit>`, then run `docker compose up -d`: every Ternakdata image is then that
version's. A `local` version is not in the registry: check out its commit and build it.

## Services and network

| Variable | Default | Description |
|---|---|---|
| `TERNAKDATA_IMAGE_TAG` | `latest` | Tag for prebuilt images pulled from `ghcr.io/moez-rd/ternakdata/*`. Set it to [stay on one version](#ternakdata-version) |
| `POSTGRES_USER` | `postgres` | PostgreSQL superuser for container initialization only |
| `POSTGRES_PASSWORD` | *(generated)* | PostgreSQL superuser password |
| `POSTGRES_PORT` | `5432` | Host port bound on `127.0.0.1` for PostgreSQL |
| `LAKEKEEPER_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `lakekeeper` |
| `CONTROL_PLANE_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `ternakdata` |
| `OPENFGA_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `openfga`: OpenFGA, which keeps Lakekeeper's [grants](./authentication.md#catalog-grants). OpenFGA publishes no port |
| `BACKUP_DB_PASSWORD` | *(generated)* | Password for PostgreSQL role `backup`, which may copy the whole server, and reach the two tables of the [backup history](./backup.md#in-the-api) and no other |
| `LAKEKEEPER_PORT` | `8181` | Host port bound on `127.0.0.1` for Lakekeeper, for [debugging](./authentication.md#debugging-lakekeeper) |
| `LAKEKEEPER_ENCRYPTION_KEY` | *(generated)* | Encrypts storage credentials in Lakekeeper's database |
| `RUSTFS_PORT` | `9000` | Host port bound on `127.0.0.1` for RustFS S3 API |
| `RUSTFS_CONSOLE_PORT` | `9001` | Host port bound on `127.0.0.1` for RustFS web console |
| `RUSTFS_ACCESS_KEY` | `ternakdata` | RustFS root access key, also the RustFS web console login. Only RustFS and `rustfs-setup` get it |
| `RUSTFS_SECRET_KEY` | *(generated)* | RustFS root secret key |
| `CONTROL_PLANE_S3_ACCESS_KEY` | `ternakdata-control-plane` | The control plane's own [RustFS user](./architecture.md#object-storage-access), which Lakekeeper also uses. `rustfs-setup` creates it at every start |
| `CONTROL_PLANE_S3_SECRET_KEY` | *(generated)* | Its secret key. A changed value takes effect at the next `docker compose up` |
| `S3_REGION` | `us-east-1` | S3 region name passed to clients and runners |
| `SPARK_CONNECT_PORT` | `15002` | Host port bound on `127.0.0.1` for the shared Spark Connect server |
| `CONTROL_PLANE_PORT` | `8000` | Host port for the control plane and web console |
| `CONTROL_PLANE_BIND` | `127.0.0.1` | Host interface bound for the control plane port |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Trusted proxy IPs for `X-Forwarded-Proto` and `X-Forwarded-For` |
| `ALLOWED_HOSTS` | `127.0.0.1,localhost,[::1],control-plane` | Comma-separated hostnames accepted on `/mcp` (DNS rebinding protection) |

## Control plane and runs

| Variable | Default | Description |
|---|---|---|
| `SECRETS_ENCRYPTION_KEY` | *(generated)* | Encrypts saved connection secrets, code secrets (Git tokens) and the issuer's signing keys |
| `INTERNAL_TOKEN` | *(generated)* | Shared secret authenticating the orchestrator to `/internal/v1` |
| `ISSUER_URL` | `http://control-plane:8000` | The control plane's [issuer](./authentication.md#machine-identities) (`iss`), as Lakekeeper, Spark and runs reach it. Lakekeeper's `LAKEKEEPER__OPENID_PROVIDER_URI` |
| `RUN_TOKEN_LIFETIME` | `PT10M` | How long a [run token](./jobs-and-runs.md#run-tokens) lasts (`PT1M` to `PT1H`). Runs renew theirs while they run |
| `CONTROL_PLANE_URL` | `http://control-plane:8000` | Control plane URL reached by the orchestrator |
| `QUERY_TIMEOUT` | `PT2M` | ISO 8601 duration limit per SQL query or endpoint call |
| `ALLOW_PRIVATE_SOURCES` | `false` | Allow REST API connections to call loopback or private IPs (development only) |
| `VOLUME_MAX_FILE_SIZE` | `10GiB` | Largest file [uploaded to a volume](./volumes.md#uploading-and-downloading). At most 10,000 parts of `VOLUME_PART_SIZE` |
| `VOLUME_PART_SIZE` | `16MiB` | Bytes in each part of an upload (`5MiB` to `512MiB`) |
| `VOLUME_MAX_UPLOADS` | `4` | Uploads one person or service account may have open at once |
| `WORKSPACE_MAX_FILE_SIZE` | `1MiB` | Largest file in a [workspace](./workspaces.md) |
| `WORKSPACE_MAX_SIZE` | `500MiB` | Most all of one workspace's files may hold together |
| `WORKSPACE_MAX_PER_MEMBER` | `20` | Most workspaces a member may add to one project, private and shared together |
| `MAX_CONCURRENT_RUNS` | `4` | Maximum simultaneous runs per orchestrator replica |
| `RUN_TIMEOUT_SECONDS` | `3600` | Maximum duration (seconds) of a single run, or of installing an [environment](./architecture.md#environments), before it is stopped. Read by the orchestrator and the control plane: an ingestion run's [storage keys](./jobs-and-runs.md#storage-keys) last this long (15 minutes to 12 hours) |
| `RUN_CPUS` | `2` | CPUs each [run container](./architecture.md#run-containers) or build container may use |
| `RUN_MEMORY` | `4g` | Memory each run or build container may use (`k`, `m`, `g`; at least `512m`), its Spark included, without swap. A dbt run's Spark gets half |
| `ORCHESTRATOR_LOG` | `info` | `tracing` log filter (`RUST_LOG`) for the orchestrator |

## Backup

See [Backup](./backup.md).

| Variable | Default | Description |
|---|---|---|
| `BACKUP_FOLDER` | *(unset)* | The backup destination: a folder of this machine, empty at first. Backups are off without this and without the S3 settings, and refused with both |
| `BACKUP_S3_ENDPOINT` | *(unset)* | Or [S3 storage](./backup.md#s3-storage): its address, with `https://` or `http://` |
| `BACKUP_S3_BUCKET` | *(unset)* | A bucket that exists |
| `BACKUP_S3_FOLDER` | *(unset)* | A folder in it, empty at first. Unset, the whole bucket |
| `BACKUP_S3_ACCESS_KEY` | *(unset)* | The key. Only the backup service gets it. [The rights it needs](./backup.md#s3-storage) |
| `BACKUP_S3_SECRET_KEY` | *(unset)* | Its secret |
| `BACKUP_SCHEDULE` | `0 2 * * *` | When [a backup is made](./backup.md#every-day): a cron expression [as a job's](./jobs-and-runs.md#schedule-triggers), in quotes |
| `BACKUP_TIMEZONE` | `UTC` | The time zone of the schedule, and of the days and weeks below, such as `Asia/Jakarta` |
| `BACKUP_KEEP_DAILY` | `7` | Of how many days the newest backup [is kept](./backup.md#which-are-kept). At least 1 |
| `BACKUP_KEEP_WEEKLY` | `4` | Of how many weeks the newest backup is kept too. `0` for none |
| `BACKUP_CHECK_PARTS` | `7` | After each backup of the schedule, one of so many [parts is read again](./backup.md#checks). `1` to `256`, or `0` for none |
| `BACKUP_RECOVERY_PASSWORD` | *(generated)* | Opens every backup in the destination. Only the backup service gets it. [Save it outside the server](./backup.md#what-to-keep-outside-the-server) |

## Authentication (OIDC)

Leave `OIDC_ISSUER` unset to disable authentication (requests without a `tdk_…` token act
as the local platform admin). See [Authentication & Users](./authentication.md).

| Variable | Default | Description |
|---|---|---|
| `OIDC_ISSUER` | *(unset)* | Browser-facing OIDC issuer URL |
| `OIDC_INTERNAL_URL` | *(unset)* | IdP base URL as the control plane reaches it (discovery, JWKS, token calls), when `OIDC_ISSUER` is a localhost URL |
| `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | *(unset)* | Confidential OIDC client credentials for the control plane |
| `OIDC_SCOPES` | `openid profile email` | OIDC scopes requested at browser login |
| `OIDC_GROUPS_CLAIM` | `groups` | Claim listing a user's group names |
| `SESSION_LIFETIME` | `PT8H` | Browser session lifetime (ISO 8601 duration) |
| `PLATFORM_ADMINS` | `""` | Comma-separated verified emails promoted to platform admin on first login |
