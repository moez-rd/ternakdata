# Quickstart

Run Ternakdata locally and walk through one full flow: ingest a PostgreSQL database into
Iceberg, query it with Spark SQL, and publish a parameterized data endpoint.

## Prerequisites

- **Docker** (with `docker compose`)
- **[Bun](https://bun.sh)** (for `setup-env` and the web console)
- **[uv](https://docs.astral.sh/uv/)** (Python 3.15+, for the control plane)

## 1. Start the platform

Clone the repository and generate the `.env` files with random secrets:

```sh
git clone https://github.com/moez-rd/ternakdata.git
cd ternakdata
bun install
bun run setup-env
```

Start the backing services, the orchestrator, and the example shop PostgreSQL source:

```sh
docker compose -f compose.yaml -f examples/source-postgres/compose.yaml up -d
bun run control-plane:migrate
```

In two terminals, start the control plane and the web console:

```sh
bun run control-plane:dev      # API and MCP at http://127.0.0.1:8000
```

```sh
bun run console:dev            # Console at http://localhost:5173/console/
```

Open `http://localhost:5173/console/`. Without an identity provider configured, login is
off and you act as the local platform admin.

## 2. Create a project and a catalog

1. Click **New project**, enter name `Sales` (slug `sales`), and create it.
2. Inside `Sales`, open **Catalogs** → **New catalog**, enter name `Lab` (slug `lab`), and
   create it. Ternakdata creates a warehouse in Lakekeeper and a dedicated bucket in
   RustFS.

## 3. Connect and ingest the example database

The example shop database runs inside Docker Compose as `source-postgres` (published on
host port `5433`).

::: tip Host vs. compose address
While the control plane runs on the host and the orchestrator runs inside Docker Compose,
`127.0.0.1:5433` is reachable from the host (**Test connection**, **Show tables**) while
`source-postgres:5432` is reachable from the orchestrator container (**Run now**). Adding
`127.0.0.1 source-postgres` to your hosts file and setting `SOURCE_POSTGRES_PORT=5432` (or
running the orchestrator on the host with `bun run orchestrator:dev`) lets both use the
same address.
:::

1. Open **Connections** → **New connection** (PostgreSQL):

   | Field | Value |
   |---|---|
   | Name | `Shop DB` (`shop-db`) |
   | Host | `127.0.0.1` (or `source-postgres` inside compose) |
   | Port | `5433` (or `5432` inside compose) |
   | Database | `shop` |
   | User | `shop_reader` |
   | Password | `shop-reader-example` |

2. Open **Pipelines** → **New pipeline**:
   - **Connection**: `shop-db`
   - **Into catalog**: `lab`, **Namespace**: `shop_raw`
   - Pick the four tables:

   | Table | Mode | Primary key | Cursor |
   |---|---|---|---|
   | `customers` | `merge` | `id` | `updated_at` |
   | `products` | `replace` | — | — |
   | `orders` | `merge` | `id` | `updated_at` |
   | `order_items` | `merge` | `order_id`, `line_no` | `updated_at` |

3. Click **Run now**. Once the run finishes (`succeeded`), the four Iceberg tables appear
   under **Catalogs** → `lab` → `shop_raw`.

## 4. Query with Spark SQL

Open **Query** in project `sales` and run:

```sql
SELECT status, count(*) AS orders
FROM lab.shop_raw.orders
GROUP BY status
ORDER BY status
```

Tables are always addressed in full: `catalog.namespace.table`.

## 5. Publish a data endpoint

1. Open **Endpoints** → **New endpoint**, name it `Customer orders` (`customer-orders`),
   with this query:

   ```sql
   SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
          SUM(i.quantity * i.unit_price) AS total
   FROM lab.shop_raw.orders o
   JOIN lab.shop_raw.order_items i ON i.order_id = o.id
   WHERE o.customer_id = :customer AND CAST(o.ordered_at AS DATE) >= :since
   GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
   ORDER BY o.id
   ```

2. Click **Add :customer, :since from the query** and set their types:

   | Parameter | Type | Default |
   |---|---|---|
   | `customer` | Whole number (`integer`) | *(required)* |
   | `since` | Date (`date`) | `2000-01-01` |

3. Save the endpoint and test it on its page (**Call it** with `customer = 7`), or call it
   over HTTP:

   ```sh
   curl "http://127.0.0.1:8000/api/v1/projects/sales/endpoints/customer-orders/data?customer=7&format=csv"
   ```

## Next steps

- Transform the raw tables with dbt: [Transformations](./transformations.md)
- Schedule pipelines and dbt models: [Jobs & Runs](./jobs-and-runs.md)
- Connect AI agents over MCP or create service account tokens: [AI Agents & MCP](./agents-and-mcp.md)
- Enable login with Keycloak or your own OIDC provider: [Authentication & Users](./authentication.md)
