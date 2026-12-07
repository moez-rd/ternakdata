# Example: a dbt project for the shop

A transformation of the shop data that
[`examples/source-postgres`](../source-postgres) loads: it cleans the raw tables up and
builds tables to report from. Ternak Data runs it from this folder of the repository,
with dbt on Spark.

## What it builds

From `shop_raw`, the namespace the pipeline loads:

| Namespace | Model | What it is | Built as |
|---|---|---|---|
| `shop_staging` | `stg_customers`, `stg_products`, `stg_orders`, `stg_order_items` | The raw tables, renamed and typed; order lines get `amount` | Views |
| `shop_mart` | `fct_order_lines` | One row per order line, with its order's date, status and customer | Incremental table: each run merges the lines that changed |
| `shop_mart` | `fct_daily_sales` | Orders, items and revenue per day, cancelled orders left out | Table |
| `shop_mart` | `dim_customers` | Customers, with their first and last order and what they spent | Table |

The tests in `_staging.yml` and `_marts.yml` check keys, order statuses and the
references between tables. `dbt build` runs them after the models they test: a failing test
stops what depends on it.

## How it fits Ternak Data

- **A model's schema is its namespace.** `macros/generate_schema_name.sql` makes
  `+schema: shop_mart` mean the namespace `shop_mart`. Without it, dbt would write to
  `<default namespace>_shop_mart`.
- **Models land in the transformation's catalog**, the one it is set to write to.
- **Sources may be in any catalog of the project.** `shop_raw` has no catalog in its
  name, so it is read from the transformation's catalog. A source in another catalog
  names it: `schema: raw.shop_raw` reads from catalog `raw`.
- **Tables are Iceberg** (`+file_format: iceberg`), so the incremental model can merge.
- **No `profiles.yml`**: the dbt runner writes its own, with no secrets in the
  repository.

## Run it

You need:

1. The shop loaded into a catalog, as [`examples/source-postgres`](../source-postgres)
   shows: a pipeline that writes `shop_raw` in a catalog such as `lab`.
2. This folder in a Git repository the orchestrator can clone, **committed**: a run
   checks out the branch, not your working copy.
3. The orchestrator running (`bun run orchestrator:dev`): it starts the runs.

In the console, in the same project: **Transformations** → new transformation:

| Field | Value |
|---|---|
| Repository URL | The repository's URL, such as `https://github.com/<you>/ternakdata.git`, or `file:///C:/path/to/TernakData` for your own clone |
| Branch or tag | `main` |
| Folder | `examples/dbt-shop` |
| Into catalog | `lab`, where `shop_raw` is |
| Default namespace | `analytics` (no model here uses it) |

A `file://` URL works only when `control-plane/.env` has `ALLOW_LOCAL_REPOSITORIES=true`,
which is meant for development; the dbt runner clones it from the disk of the machine
the orchestrator runs on. A private repository needs an access token.

**Run now.** The run shows the commit it built and each model and test, with what it
wrote. Then query the results:

```sql
SELECT order_date, orders, revenue FROM lab.shop_mart.fct_daily_sales ORDER BY order_date DESC
```

After `changes.sql` and another pipeline run, the next transformation run merges only
the order lines that changed into `fct_order_lines`.

## Run it without Ternak Data

The dbt runner can run it on its own, from a run spec: see
[`runners/dbt`](../../runners/dbt).
