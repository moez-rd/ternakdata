# dlt runner

Runs an ingestion of Ternakdata: copies PostgreSQL tables (dlt's `sql_database`) or
REST API resources (dlt's `rest_api`) into Iceberg tables of a catalog, with
[dlt](https://dlthub.com/docs), through the Iceberg REST catalog (Lakekeeper). Reading a
source is its connector's `read.py`, in [`packages/connectors`](../../packages/connectors)
(see [Connectors](../../docs/architecture.md#connectors)). Transformations have a runner of their own: [`runners/dbt`](../dbt).

One process runs one run, in a [run container](../../docs/architecture.md#run-containers)
of the runner image ([`../Dockerfile`](../Dockerfile)). The [orchestrator](../../orchestrator)
starts it, writes the run spec (JSON) the control plane made to its stdin, and reads the result from its
stdout; what it writes to stderr becomes the run's log. The runner reads no
configuration of its own and keeps nothing between runs: dlt keeps the pipeline's state
(its cursors) in the target bucket, and restores it at the start of each run.

```sh
uv --directory runners/dlt run dlt-runner < spec.json
```

## Run spec

`src/dlt_runner/spec.py` (`RunSpec`) is the contract. `kind` picks the connector, and
`settings` and `source` are that connector's models (`models.py`). An example, with
placeholders:

```json
{
  "ingestion": "p_01a24b26",
  "kind": "postgres",
  "settings": {
    "host": "source-postgres",
    "port": 5432,
    "database": "shop",
    "user": "shop_reader",
    "sslmode": "prefer"
  },
  "secret": "…",
  "source": {
    "db_schema": "public",
    "tables": [
      {"name": "customers", "mode": "replace"},
      {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"}
    ]
  },
  "allow_private": false,
  "select": null,
  "target": {
    "catalog_uri": "http://lakekeeper:8181/catalog",
    "warehouse": "<project id>/<catalog slug>",
    "namespace": "shop_raw",
    "bucket": "ternakdata-<catalog id>",
    "auth": {"token": "…", "exchange_url": "http://control-plane:8000/oauth/token"}
  },
  "storage": {"endpoint": "http://rustfs:9000", "access_key": "…", "secret_key": "…", "session_token": "…"},
  "full_refresh": false
}
```

A spec holds secrets: never commit one.

| Field | Means |
|---|---|
| `secret` | The connection's secret: for PostgreSQL the password; `null` when its settings need none |
| `allow_private` | Whether a REST API's requests, redirects and next-page links may go to private addresses (127.0.0.1, 10.x, ...). The control plane sets it from `ALLOW_PRIVATE_SOURCES` |
| `select` | The tables (or resources) this run copies; `null` copies all of them |
| `target.auth` | The [run token](../../docs/jobs-and-runs.md#run-tokens) for the catalog (writer), and the control plane's token exchange that renews it |

### REST API source

```json
"kind": "rest_api",
"settings": {
  "base_url": "http://source-rest-api:8000/v1",
  "auth": {"type": "bearer"},
  "headers": {"Accept": "application/json"}
},
"secret": "…",
"source": {
  "resources": [
    {
      "name": "orders",
      "path": "orders",
      "data_selector": "data",
      "paginator": {"type": "json_link", "next_url_path": "next"},
      "mode": "merge",
      "primary_key": ["id"],
      "cursor": {"field": "updated_at", "param": "updated_since", "initial_value": "2026-01-01"}
    },
    {"name": "order_items", "path": "orders/{orders.id}/items", "mode": "append"}
  ]
}
```

| Field | Means |
|---|---|
| `auth.type` | `none`, `bearer`, `api_key` (`name`, `location`: header or query), `basic` (`username`), `oauth2_client_credentials` (`token_url`, `client_id`, `scope`). `secret` is the token, key, password or client secret |
| `data_selector` | Where the rows are in the body, as dots. Absent: dlt finds them |
| `paginator.type` | `auto` (default), `single_page`, `json_link`, `header_link`, `offset`, `page_number`, `cursor`; fields as in the connector's `rest_api/models.py` |
| `params` | Query parameters sent with every request |
| `cursor` | Each row's `field` that grows; its last value goes in the query parameter `param`, `initial_value` on the first run |
| `max_nesting` | Nested lists that become child tables (`orders__lines`), 0 to 3, default 1. Deeper ones stay as JSON text |
| `{parent.field}` in `path` | A child resource: one request per row of the top-level resource `parent`. Its rows get `field` as the column `_<parent>_<field>`. It takes no cursor |

Requests are GET and answers JSON. dlt retries 429 and 5xx answers, honouring
`Retry-After`. New fields become new columns.

### Modes

- `replace`: the target table becomes a copy of the source table.
- `append`: rows are added. With a `cursor`, only rows past the last run's cursor;
  without one, every row again on every run.
- `merge`: rows are upserted by `primary_key`: those past the cursor, or, for a REST
  resource without one, every row read.

### Python source

`"kind": "python"` runs code: `code` holds the published version's files, by path below the
folder, and `connection` the kind and settings (a custom connection's values by name) of
the connection its code gets, if any; `secret` is that connection's. The runner writes the
files to a temporary folder, puts the main file's folder first on `sys.path` and the
version's packages (`/environment`) last, and calls `function` in `main` with `settings`
and `secret`, those it takes. It loads every resource the result gives, a `DltSource`, a
resource or a list of them, into tables only, and takes no `select`.

```json
"kind": "python",
"source": {"folder": "ingest/shop", "main": "shop.py", "function": "source"},
"code": {"version": 3, "files": {"shop.py": "import dlt\n..."}},
"connection": {"kind": "custom", "settings": {"base_url": "https://api.example.com"}}
```

`full_refresh` starts the spec's tables over: dlt empties them, forgets their cursors,
and copies every row again (its `drop_data` refresh). The tables themselves stay, with
their schema and their history, and tables `select` leaves out are left as they are.
Use it when the target has drifted from the source, for example after rows were deleted
there, which `append` and `merge` never carry over.

## Result

stdout carries exactly one line, the result. Everything else, dlt's logs and what code
prints, even from a process it starts, goes to stderr, with the spec's secrets and any JWT
replaced by `***`.

```json
{"status": "succeeded", "result": {"tables": [{"name": "orders", "rows": 10}]}, "error": null}
```

`rows` counts the rows written in this run. Exit codes: 0 succeeded, 1 the run failed
(`error` says why, with secrets from the spec removed), 2 the spec is not valid.

## Notes

- The runner normally runs in a [run container](../../docs/architecture.md#run-containers),
  on the `runs-internet` network, where `http://lakekeeper:8181` and `http://rustfs:9000`
  resolve directly. It starts no Spark. A runner
  started on the host reaches RustFS only if `rustfs` resolves there too (for example
  `127.0.0.1 rustfs` in the hosts file), because Lakekeeper signs file URLs with that
  host.
- dlt also writes its own state files (`_dlt_loads`, `_dlt_pipeline_state`,
  `_dlt_version`) into the bucket, beside the tables, with the `storage` keys. These are
  temporary STS keys that reach only `<bucket>/<namespace>/` and last as long as a run may.
  Table data itself goes through the catalog server (remote signing).
- The run token lives about 10 minutes. A background thread trades it at the token
  exchange (RFC 8693) when a quarter of its lifetime is left, for as long as the run lasts;
  PyIceberg sends the current token to the catalog server and on every signing request
  (`src/dlt_runner/tokens.py`). The control plane refuses once the run has ended.
- dlt's usage reports to dltHub are turned off.
