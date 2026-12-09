# Example: a PostgreSQL source

A stand-in operational database—a small online shop on its own PostgreSQL 17 server—for
testing pipelines, incremental merges and data endpoints. See
[Connections & Pipelines](../../docs/connections-and-pipelines.md) and
[Queries & Data Endpoints](../../docs/queries-and-endpoints.md) for full feature guides.

## What it sets up

Server `source-postgres`, published at `127.0.0.1:5433` (override with
`SOURCE_POSTGRES_PORT` in `.env`), database `shop`, schema `public`. The seed data is
deterministic across fresh starts:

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

From the repo root:

```sh
docker compose -f compose.yaml -f examples/source-postgres/compose.yaml up -d
```

Or add `examples/source-postgres/compose.yaml` to `COMPOSE_FILE` in the root `.env`.

## Load it into a catalog

In a project with an active catalog (for example `lab`):

1. **Connections** → new PostgreSQL connection (`shop`, user `shop_reader`, password
   `shop-reader-example`).
   - The orchestrator runs inside compose (`source-postgres:5432`), while the control
     plane on the host reaches `127.0.0.1:5433` for **Test connection** and **Show
     tables**. Add `127.0.0.1 source-postgres` to your hosts file with
     `SOURCE_POSTGRES_PORT=5432` (or run `bun run orchestrator:dev` on the host) so both
     use the same address.
2. **Pipelines** → new pipeline into namespace `shop_raw`:

   | Table | Mode | Primary key | Cursor |
   |---|---|---|---|
   | `customers` | `merge` | `id` | `updated_at` |
   | `products` | `replace` | — | — |
   | `orders` | `merge` | `id` | `updated_at` |
   | `order_items` | `merge` | `order_id`, `line_no` | `updated_at` |

3. **Run now**, then query:

   ```sql
   SELECT status, count(*) AS orders
   FROM lab.shop_raw.orders
   GROUP BY status
   ORDER BY status
   ```

## Example data endpoint (`customer-orders`)

Create an endpoint in **Endpoints** with parameters `customer` (`integer`, required) and
`since` (`date`, default `2000-01-01`):

```sql
SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
       SUM(i.quantity * i.unit_price) AS total
FROM lab.shop_raw.orders o JOIN lab.shop_raw.order_items i ON i.order_id = o.id
WHERE o.customer_id = :customer AND CAST(o.ordered_at AS DATE) >= :since
GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
ORDER BY o.id
```

See [Queries & Data Endpoints](../../docs/queries-and-endpoints.md) and
[AI Agents & MCP](../../docs/agents-and-mcp.md) for sharing endpoints and calling them
with `tdk_…` tokens.

## Simulate new shop activity

`changes.sql` adds 10 orders, advances 20 open orders, and updates 1 customer:

```sh
docker compose exec source-postgres psql -U postgres -d shop -f /examples/changes.sql
```

Run the pipeline again: incremental `merge` writes only the ~1 customer, ~30 orders and
~15 order lines that changed, while `products` reloads via `replace`.

## Start over

`docker compose down -v` wipes `source-postgres-data` along with the rest of the stack.
