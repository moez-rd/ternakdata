# Quickstart

Run Ternakdata locally and walk through one full flow: ingest a PostgreSQL database into
Iceberg, query it with Spark SQL, and share a parameterized query endpoint.

## Prerequisites

- **Docker** (with `docker compose`)
- **[uv](https://docs.astral.sh/uv/)** (for `setup-env`; or any Python 3)
- **[Bun](https://bun.sh)** (for `bun run` shortcuts)

## 1. Start the platform

Clone the repository and generate the `.env` files with random secrets:

```sh
git clone https://github.com/moez-rd/ternakdata.git
cd ternakdata
bun run setup-env
```

Start Ternakdata together with the example shop PostgreSQL source (database migrations run
automatically on startup):

```sh
docker compose -f compose.yaml -f examples/source-postgres/compose.yaml up -d
```

Open `http://localhost:8000/console/`. Without an identity provider configured, login is
off and you act as the local platform admin.

## 2. Create a project and a catalog

1. Click **New project**, enter name `Sales` (slug `sales`), and create it.
2. Inside `Sales`, open **Catalogs** → **New catalog**, enter name `Lab` (slug `lab`), and
   create it. Ternakdata creates a warehouse in Lakekeeper and a dedicated bucket in
   RustFS.

## 3. Connect and ingest the example database

The example shop database runs inside Docker Compose as `source-postgres` (port `5432`
inside Compose, published on host port `5433`). See [PostgreSQL Source](/examples/source-postgres)
for its schema details and how to simulate incremental changes with `changes.sql`.

1. Open **Connections** → **New connection** (PostgreSQL):

   | Field | Value |
   |---|---|
   | Name | `Shop DB` (`shop-db`) |
   | Host | `source-postgres` |
   | Port | `5432` |
   | Database | `shop` |
   | User | `shop_reader` |
   | Password | `shop-reader-example` |

2. Open **Ingestions** → **New ingestion**:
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

## 5. Share a query endpoint

1. Open **Data sharing** → **New share**, name it `Partners` (`partners`) and keep
   **HTTP** checked.
2. On the share's page, click **New endpoint**, name it `Customer orders`
   (`customer-orders`), with this query:

   ```sql
   SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
          SUM(i.quantity * i.unit_price) AS total
   FROM lab.shop_raw.orders o
   JOIN lab.shop_raw.order_items i ON i.order_id = o.id
   WHERE o.customer_id = :customer AND CAST(o.ordered_at AS DATE) >= :since
   GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
   ORDER BY o.id
   ```

3. Click **Add :customer, :since from the query** and set their types:

   | Parameter | Type | Default |
   |---|---|---|
   | `customer` | Whole number (`integer`) | *(required)* |
   | `since` | Date (`date`) | `2000-01-01` |

4. Save the endpoint and test it on its page (**Call it** with `customer = 7`), or call it
   over HTTP:

   ```sh
   curl "http://localhost:8000/api/v1/projects/sales/shares/partners/endpoints/customer-orders/data?customer=7&format=csv"
   ```

5. To give it to someone outside the project, add them under **Consumers** on the share's
   page. See [Data sharing](./data-sharing.md).

## Next steps

- Transform the raw tables with dbt: [Transformations](./transformations.md)
- Schedule ingestions and dbt models: [Jobs & Runs](./jobs-and-runs.md)
- Connect AI agents over MCP or create service account tokens: [AI Agents & MCP](./agents-and-mcp.md)
- Enable login with Keycloak or your own OIDC provider: [Authentication & Users](./authentication.md)
