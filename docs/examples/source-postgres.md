# PostgreSQL Source

A stand-in operational database — a small online shop on its own PostgreSQL 17 server — for testing ingestions, incremental merges and query endpoints. Source files live in [`examples/source-postgres`](https://github.com/moez-rd/ternakdata/tree/main/examples/source-postgres).

See [Connections & Ingestions](/ingestion), [PostgreSQL](/connectors/postgres), [SQL editor](/sql-editor) and [Data sharing](/data-sharing) for full feature guides.

## What it sets up

Server `source-postgres`, published at `127.0.0.1:5433` (override with `SOURCE_POSTGRES_PORT` in `.env`), database `shop`, schema `public`. The seed data is deterministic across fresh starts:

| Table | Rows | Primary key | Changes over time |
|---|---|---|---|
| `customers` | 50 | `id` | `updated_at` |
| `products` | 12 | `id` | `updated_at` |
| `orders` | 500 | `id` | `updated_at`, and `status` advances toward `delivered` or `cancelled` |
| `order_items` | 1001 | `order_id`, `line_no` | `updated_at` |

| Login | Password | Purpose |
|---|---|---|
| `shop_reader` | `shop-reader-example` | Read-only login for Ternakdata connections |
| `postgres` | `shop-admin-example` | Admin login for inspecting or running `changes.sql` |

## Run it

The [installer](/quickstart) offers it (**example shop database**), and it is in the install
folder as `example-shop.yaml`. In a clone of the repository (see [Development](/development)):

```sh
docker compose -f compose.yaml -f examples/source-postgres/compose.yaml up -d
```

Or add `examples/source-postgres/compose.yaml` to `COMPOSE_FILE` in the root `.env`.

## Load it into a catalog

In a project with an active catalog (for example `lab`):

1. **Connections** → create a PostgreSQL connection (host `source-postgres`, port `5432`, database `shop`, user `shop_reader`, password `shop-reader-example`). Both the control plane (**Check connection**, **Show tables**) and ingestion runs (**Run**) run inside compose and reach `source-postgres:5432` directly.
2. **Ingestions** → new ingestion into namespace `shop_raw`, [run as](/jobs-and-runs#run-as-account) a service account:

   | Table | Mode | Primary key | Cursor |
   |---|---|---|---|
   | `customers` | `merge` | `id` | `updated_at` |
   | `products` | `replace` | — | — |
   | `orders` | `merge` | `id` | `updated_at` |
   | `order_items` | `merge` | `order_id`, `line_no` | `updated_at` |

3. The form offers to [give](/projects-and-catalogs#grants) that service account `write` on the namespace: leave it on.
4. **Run**, then query:

   ```sql
   SELECT status, count(*) AS orders
   FROM lab.shop_raw.orders
   GROUP BY status
   ORDER BY status
   ```

## Example query endpoint (`customer-orders`)

In **Data sharing**, create an endpoint with parameters `customer` (`integer`, required) and `since` (`date`, default `2000-01-01`), [run as](/data-sharing#run-as-account) a service account with a [grant](/projects-and-catalogs#grants) to `read` the catalog:

```sql
SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
       SUM(i.quantity * i.unit_price) AS total
FROM lab.shop_raw.orders o JOIN lab.shop_raw.order_items i ON i.order_id = o.id
WHERE o.customer_id = :customer AND CAST(o.ordered_at AS DATE) >= :since
GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
ORDER BY o.id
```

See [Data sharing](/data-sharing) and [AI Agents & MCP](/agents-and-mcp) for giving it to consumers in a collection and calling it with `tdk_…` tokens.

## Simulate new shop activity

`changes.sql` adds 10 orders, advances 20 open orders, and updates 1 customer:

```sh
docker compose exec source-postgres psql -U postgres -d shop -f /examples/changes.sql
```

Run the ingestion again: incremental `merge` writes only the ~1 customer, ~30 orders and ~15 order lines that changed, while `products` reloads via `replace`.

## Start over

`docker compose down -v` wipes `source-postgres-data` along with the rest of the stack.
