# Connections & Ingestions

A **connection** holds the credentials and network settings to reach an external data
source. An **ingestion** uses a connection to copy selected tables or resources into an
Iceberg namespace of a catalog, powered by [dlt](https://dlthub.com/docs).

Each connection has a **kind**, served by a connector, and one write-only `secret`: a
database password, an API token or a client secret, as its kind takes it. Secrets are encrypted at rest with
`SECRETS_ENCRYPTION_KEY`. Once saved, a secret can be replaced but never read back; logs and
error messages redact it automatically.

## Connections

What the console and the API offer for a connection depends on its connector's
**capabilities**:

| Capability | Offers | PostgreSQL | REST API |
|---|---|---|---|
| `check` | **Test connection**: connect and sign in | yes | yes |
| `list_objects` | **Show tables**: the tables it may read, with columns and primary keys | yes | |
| `sample` | **Try**: the first page of a resource, before saving it | | yes |
| `incremental` | A `cursor`, to copy only what changed since the last run | yes | yes |
| `merge` | The `merge` mode | yes | yes |

`GET /api/v1/connectors` lists each kind with its capabilities and the JSON Schemas of its
settings and source; the console builds its forms from them.

### PostgreSQL

Use a read-only database role granted `SELECT` on the tables you want to copy.

| Field | Description |
|---|---|
| `host`, `port` | Server address (default port `5432`) |
| `database` | Database name |
| `user` | Login user |
| `secret` | The user's password |
| `sslmode` | `disable`, `allow`, `prefer` (default), `require`, `verify-ca` or `verify-full` |

Use **Show tables**, on the connection or when building an ingestion, to see the tables of a
schema with their columns and primary keys.

### REST API

Reads JSON endpoints over HTTP `GET`. By default, requests, redirects and pagination links
to loopback, link-local or private network addresses (`127.0.0.1`, `10.x`, `192.168.x`, …)
are blocked unless `ALLOW_PRIVATE_SOURCES=true` is set in `.env`.

| Field | Description |
|---|---|
| `base_url` | Base URL under which all resource paths live (for example `https://api.example.com/v1`) |
| `auth` | Authentication method (see table below) |
| `secret` | Token, API key, password or client secret, as `auth` says |
| `headers` | Optional non-secret HTTP headers sent with every request |
| `check_path` | Optional path under `base_url` that answers `2xx`, used by **Test connection** |

Supported `auth` types:

| Type | Behavior |
|---|---|
| `none` | No authentication |
| `bearer` | Sends `Authorization: Bearer <secret>` |
| `api_key` | Sends `<secret>` in header or query parameter `name` (default header `X-API-Key`) |
| `basic` | HTTP Basic authentication with `username` and `<secret>` |
| `oauth2_client_credentials` | Fetches and renews a bearer token from `token_url` with `client_id`, `<secret>` and optional `scope` |

## Ingestions

An ingestion writes into one target **catalog** and **namespace**. Table files are written
through Lakekeeper (remote signing) into the catalog's RustFS bucket, while dlt stores its
incremental cursor state alongside the tables in the same bucket—nothing is kept on the
runner's local disk between runs.

### Write modes

| Mode | Behavior |
|---|---|
| `replace` | Replaces the target table contents with a fresh copy of the source on every run |
| `append` | Appends rows. With a cursor, copies only rows past the last run's cursor; without one, appends every row read |
| `merge` | Upserts rows by `primary_key`. Requires at least one primary key column |

### PostgreSQL ingestion settings

- **Schema** (`db_schema`): Source PostgreSQL schema (default `public`).
- **Tables**: One or more tables, each with its `mode`, `primary_key` (required for
  `merge`; pre-filled from the source table), and optional `cursor` column (for example
  `updated_at` or a monotonically increasing `id`) for incremental reads.

### REST API ingestion resources

Each resource becomes an Iceberg table in the target namespace. Nested JSON objects flatten
into columns (`address.city` → `address__city`), and nested lists up to `max_nesting`
(0–3, default `1`) become child tables (`orders__lines`); deeper lists stay as JSON text.

| Field | Description |
|---|---|
| `name` | Target Iceberg table name |
| `path` | Path relative to `base_url` (for example `orders`, or `orders/{orders.id}/items`) |
| `data_selector` | Dot path to the array of rows in the JSON body (for example `data.items`). Leave empty to let dlt detect it |
| `params` | Static query parameters sent on every request |
| `mode`, `primary_key` | Write mode (`replace`, `append`, `merge`) and primary key columns |
| `cursor` | Incremental query state: row `field` that grows, query `param` to send its latest value in, and `initial_value` for the first run |
| `paginator` | How pages are fetched (see below) |

Use **Try** on any resource card in the console to fetch and preview up to 20 rows from
its first page before saving.

#### Pagination options

| Paginator | Settings |
|---|---|
| `auto` | Automatic detection (default) |
| `single_page` | One request only |
| `json_link` | Next-page URL at dot path `next_url_path` in the JSON body |
| `header_link` | RFC 5988 `Link` response header (`next`) |
| `offset` | Offset/limit parameters (`limit`, `offset_param`, `limit_param`, optional `total_path`) |
| `page_number` | Page number parameter (`page_param`, `base_page`, optional `total_path`) |
| `cursor` | Opaque cursor token at `cursor_path` in the body, sent in query parameter `cursor_param` |

#### Child resources

Include `{<parent>.<field>}` in `path` (for example `orders/{orders.id}/items`) to fetch a
detail endpoint once per row of top-level resource `<parent>`. Each child row automatically
receives the parent value in column `_<parent>_<field>` (for example `_orders_id`), which
can be part of its `primary_key`. Child resources cannot define their own incremental
cursor.

## Running an ingestion

When starting a manual run (**Run now**) or configuring a [job](./jobs-and-runs.md), two
optional parameters customize the run:

- **Table selection** (`tables`): Run only a subset of the ingestion's tables or resources.
  When a child resource is selected, its parent resource is still read to supply path IDs.
- **Full refresh** (`full_refresh`): Empties the selected target tables, resets their
  saved cursors, and reloads all rows from scratch while preserving the tables, their
  schemas and prior Iceberg snapshot history. Use this after hard deletes in the source,
  which incremental `append` and `merge` do not propagate.
