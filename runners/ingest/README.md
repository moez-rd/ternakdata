# Ingest runner

Runs a pipeline of Ternak Data: copies PostgreSQL tables into Iceberg tables of a
catalog, with [dlt](https://dlthub.com/docs), through the Iceberg REST catalog
(Lakekeeper). Transformations have a runner of their own: [`runners/dbt`](../dbt).

One process runs one run. The control plane starts it, writes a run spec (JSON) to its
stdin and reads the result from its stdout. The runner reads no configuration of its own
and keeps nothing between runs: dlt keeps the pipeline's state (its cursors) in the
target bucket, and restores it at the start of each run.

```sh
uv --directory runners/ingest run ingest-runner < spec.json
```

## Run spec

`src/ingest_runner/spec.py` (`RunSpec`) is the contract. An example, with placeholders:

```json
{
  "pipeline": "p_01a24b26",
  "source": {
    "host": "127.0.0.1",
    "port": 5433,
    "database": "shop",
    "user": "shop_reader",
    "password": "…",
    "sslmode": "prefer",
    "db_schema": "public"
  },
  "tables": [
    {"name": "customers", "mode": "replace"},
    {"name": "orders", "mode": "merge", "primary_key": ["id"], "cursor": "updated_at"}
  ],
  "target": {
    "catalog_uri": "http://127.0.0.1:8181/catalog",
    "warehouse": "<project id>/<catalog slug>",
    "namespace": "shop_raw",
    "bucket": "ternakdata-<catalog id>",
    "auth": {
      "token_url": "http://127.0.0.1:8180/realms/ternakdata/protocol/openid-connect/token",
      "client_id": "ternakdata",
      "client_secret": "…",
      "scope": "openid"
    }
  },
  "storage": {"endpoint": "http://127.0.0.1:9000", "access_key": "…", "secret_key": "…"}
}
```

A spec holds secrets: never commit one.

Modes:

- `replace`: the target table becomes a copy of the source table.
- `append`: rows are added. With a `cursor`, only rows past the last run's cursor;
  without one, every row again on every run.
- `merge`: rows past the cursor are upserted by `primary_key`.

## Result

stdout carries exactly one line, the result; logs go to stderr.

```json
{"status": "succeeded", "tables": [{"name": "orders", "rows": 10}], "error": null}
```

`rows` counts the rows written in this run. Exit codes: 0 succeeded, 1 the run failed
(`error` says why, with secrets from the spec removed), 2 the spec is not valid.

## Notes

- The catalog server hands out the object storage's address as the compose network
  knows it (`http://rustfs:9000`). A runner on the host reaches it only if that name
  resolves there, for example with `127.0.0.1 rustfs` in the hosts file.
- dlt also writes its own state files (`_dlt_loads`, `_dlt_pipeline_state`,
  `_dlt_version`) into the bucket, beside the tables, with the `storage` credentials.
  Table data itself goes through the catalog server (remote signing).
- dlt's usage reports to dltHub are turned off.
