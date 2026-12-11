# dbt Shop

Transforms the `shop_raw` tables loaded by [PostgreSQL Source](/examples/source-postgres) into staging views, incremental Iceberg marts and data quality tests on Spark Connect. Source files live in [`examples/dbt-shop`](https://github.com/moez-rd/ternakdata/tree/main/examples/dbt-shop).

For dbt project conventions in Ternakdata (`generate_schema_name`, Iceberg models and cross-catalog sources), see [Transformations](/transformations).

## What it builds

| Namespace | Model | Description | Materialization |
|---|---|---|---|
| `shop_staging` | `stg_customers`, `stg_products`, `stg_orders`, `stg_order_items` | Cleaned types and column names; adds line `amount` | Views |
| `shop_mart` | `fct_order_lines` | One row per order line with order date, status and customer | Incremental Iceberg table (`merge`) |
| `shop_mart` | `fct_daily_sales` | Daily orders, items and revenue (excluding cancelled orders) | Iceberg table |
| `shop_mart` | `dim_customers` | Customer first/last order dates and lifetime spend | Iceberg table |

Tests in `_staging.yml` and `_marts.yml` check primary keys, order statuses and foreign-key relationships during `dbt build`.

## Run it

1. Load `shop_raw` into catalog `lab` using [PostgreSQL Source](/examples/source-postgres).
2. Push this repository (or folder) to a Git URL reachable from the orchestrator container.
3. In **Transformations** → **New transformation**:

   | Field | Value |
   |---|---|
   | Repository URL | `https://github.com/<you>/ternakdata.git` |
   | Branch or tag | `main` |
   | Project folder | `examples/dbt-shop` |
   | Into catalog | `lab` |
   | Default namespace | `analytics` |

   *(Local `file://` URLs require `ALLOW_LOCAL_REPOSITORIES=true` in `.env` and resolve inside the filesystem where the orchestrator runs.)*

4. Click **Run now**, then query:

   ```sql
   SELECT order_date, orders, revenue
   FROM lab.shop_mart.fct_daily_sales
   ORDER BY order_date DESC
   ```

After running `changes.sql` and refreshing the `shop_raw` ingestion, the next transformation run merges only changed order lines into `fct_order_lines`.

To run the dbt runner standalone without the control plane, see [`runners/dbt`](https://github.com/moez-rd/ternakdata/tree/main/runners/dbt).
