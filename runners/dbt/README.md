# dbt runner

Runs a transformation of Ternakdata: a [dbt](https://docs.getdbt.com) project, taken
from a Git repository, on a Spark of the run's own through Spark Connect, writing Iceberg
tables and views to the catalogs of the project.

One process runs one run, in a [run container](../../docs/architecture.md#run-containers)
of the runner image ([`../Dockerfile`](../Dockerfile)). The [orchestrator](../../orchestrator)
starts it, writes the run spec (JSON) the control plane made to its stdin, and reads the result from its
stdout; what it writes to stderr becomes the run's log. The runner reads no
configuration of its own and keeps nothing between runs: each run clones the repository
again, into a temporary folder that is removed afterwards.

```sh
uv --directory runners/dbt run dbt-runner < spec.json
```

It needs `git`, Java 21 and Spark 4.1 with the Iceberg jars (`SPARK_HOME`), as the runner
image has them.

## How a run goes

1. `git clone --depth 1 --branch <ref>` of the repository, and the commit it got.
2. `dbt deps` if the project has `packages.yml` or `dependencies.yml`.
3. With `--offline-after-fetch` (as the orchestrator starts it): `{"event": "fetched"}` on
   stdout, then a wait, up to 60 seconds, until the orchestrator has taken the container
   off the internet (`src/dbt_runner/offline.py`). None of the project runs before.
4. A Spark Connect server in the container (`src/dbt_runner/local_spark.py`), on
   `127.0.0.1:15002` only, with half the container's memory, stopped with the run.
5. A Spark Connect session on it with every catalog of the run, as Iceberg REST catalogs
   on Lakekeeper, the default one set as `spark.sql.defaultCatalog`.
6. A `profiles.yml` of its own, with dbt-spark's `session` method: dbt works through
   that session. A profile in the repository is never used, and needs no secrets.
7. `dbt build` (or `run`, or `test`), on the nodes the spec selects.
8. One line of result on stdout: the commit, and how every node went.

## Writing a project for it

- A model's schema is its Iceberg namespace. Override `generate_schema_name` so that
  `+schema: shop_mart` lands in `shop_mart`, not in `<default namespace>_shop_mart` as
  dbt would make it; [`examples/dbt-shop`](../../examples/dbt-shop) shows how.
- Models without a schema land in the transformation's default namespace.
- dbt-spark has no `database`: models are written to the default catalog. A source in
  another catalog of the project names it in its schema, as `schema: lab.shop_raw`.
- Set `+file_format: iceberg` for tables. `incremental` models can use the `merge`
  strategy with a `unique_key`.

## Run spec

`src/dbt_runner/spec.py` (`RunSpec`) is the contract. `dbt-runner --print-schema` prints its
JSON Schema, committed as `spec.schema.json` (the tests fail when it is stale); the control
plane's tests check its specs against it. An example, with placeholders:

```json
{
  "transformation": "transformation_01a24b26",
  "code": {
    "kind": "git",
    "url": "https://github.com/example/analytics.git",
    "ref": "main",
    "username": null,
    "token": "…"
  },
  "project_dir": "dbt",
  "spark": {
    "catalogs": [
      {
        "name": "lab",
        "uri": "http://lakekeeper:8181/catalog",
        "warehouse": "<project id>/lab",
        "auth": {"token": "…", "exchange_url": "http://control-plane:8000/oauth/token"}
      }
    ],
    "default_catalog": "lab",
    "default_namespace": "analytics"
  },
  "command": "build",
  "select": ["+fct_daily_sales"],
  "exclude": [],
  "full_refresh": false
}
```

`command`, `select`, `exclude` and `full_refresh` are what the run was asked to do.
`select` and `exclude` take dbt's node selectors, one per item (`fct_sales`,
`+fct_sales`, `tag:nightly`, `path:models/mart`); empty, every node is run.
`full_refresh` rebuilds incremental models from scratch, for `build` and `run`.

Each catalog's `auth` is a [run token](../../docs/jobs-and-runs.md#run-tokens): writer for the
default catalog, reader for the others. The catalogs' `uri` and `exchange_url` are as the
run reaches them, inside compose: Spark talks to the catalog server, and renews the
tokens at the control plane's token exchange. A spec holds secrets: never commit one.

## Result

stdout carries the result, on its last line; dbt's output, Spark's and the logs go to
stderr. Only `{"event": "fetched"}` may come before it.

```json
{"status": "failed", "result": {"commit": "3f2c…", "nodes": [
  {"name": "fct_daily_sales", "kind": "model", "status": "success", "seconds": 0.41,
   "message": null, "relation": "lab.shop_mart.fct_daily_sales"},
  {"name": "unique_dim_customers_customer_id", "kind": "test", "status": "error",
   "seconds": 0.2, "message": "Got 3 results, configured to fail if != 0", "relation": null}
]}, "error": "1 of 2 failed: unique_dim_customers_customer_id (test)"}
```

A node's status is `success`, `warn`, `error` or `skipped`. Exit codes: 0 succeeded,
1 the run failed (`error` says why, with secrets from the spec removed), 2 the spec or
the arguments are not valid.

## Notes

- Run tokens live about 10 minutes; a run may outlast many. Spark renews the token of a
  catalog it has loaded by exchanging it (RFC 8693) at the control plane, for the catalog
  and for the requests Lakekeeper signs. Spark loads a catalog only when a statement
  first names it, with the token in the session's settings then, so the runner renews
  every catalog's token in the background and updates that setting
  (`src/dbt_runner/tokens.py`). The control plane refuses once the run has ended. Spark
  hides settings named like `token` in its UI and logs.
- dbt runs one node at a time (`threads: 1`): its threads would share the one session.
- dbt's anonymous usage reports are turned off.
