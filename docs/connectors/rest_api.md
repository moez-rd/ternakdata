# REST API

Reads JSON endpoints over HTTP `GET`. Try it with the [REST API example](/examples/source-rest-api).

**Capabilities:** `check`, `sample`, `incremental`, `merge`.

## Connection

By default, requests, redirects and pagination links to loopback, link-local or private
network addresses (`127.0.0.1`, `10.x`, `192.168.x`, …) are blocked unless
`ALLOW_PRIVATE_SOURCES=true` is set in `.env`.

| Field | Description |
|---|---|
| `base_url` | Base URL under which all resource paths live (for example `https://api.example.com/v1`) |
| `auth` | Authentication method (see table below) |
| `secret` | Token, API key, password or client secret, as `auth` says |
| `headers` | Optional non-secret HTTP headers sent with every request |
| `check_path` | Optional path under `base_url` that answers `2xx`, used by **Check connection** |

Supported `auth` types:

| Type | Behavior |
|---|---|
| `none` | No authentication |
| `bearer` | Sends `Authorization: Bearer <secret>` |
| `api_key` | Sends `<secret>` in header or query parameter `name` (default header `X-API-Key`) |
| `basic` | HTTP Basic authentication with `username` and `<secret>` |
| `oauth2_client_credentials` | Fetches and renews a bearer token from `token_url` with `client_id`, `<secret>` and optional `scope` |

## Ingestion resources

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

### Pagination options

| Paginator | Settings |
|---|---|
| `auto` | Automatic detection (default) |
| `single_page` | One request only |
| `json_link` | Next-page URL at dot path `next_url_path` in the JSON body |
| `header_link` | RFC 5988 `Link` response header (`next`) |
| `offset` | Offset/limit parameters (`limit`, `offset_param`, `limit_param`, optional `total_path`) |
| `page_number` | Page number parameter (`page_param`, `base_page`, optional `total_path`) |
| `cursor` | Opaque cursor token at `cursor_path` in the body, sent in query parameter `cursor_param` |

### Child resources

Include `{<parent>.<field>}` in `path` (for example `orders/{orders.id}/items`) to fetch a
detail endpoint once per row of top-level resource `<parent>`. Each child row automatically
receives the parent value in column `_<parent>_<field>` (for example `_orders_id`), which
can be part of its `primary_key`. Child resources cannot define their own incremental
cursor.
