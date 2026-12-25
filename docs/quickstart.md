# Quickstart

Run Ternakdata locally and walk through one full flow: ingest a PostgreSQL database into
Iceberg, query it with Spark SQL, and share a parameterized query endpoint.

## Prerequisites

**Docker** with Compose 2.23.1 or later (Docker Desktop on Windows and macOS, Docker Engine
on Linux). Nothing else: no clone, no Python, no Bun.

## 1. Install

Linux and macOS:

```sh
curl -fsSL https://moez-rd.github.io/ternakdata/install.sh | sh
```

Windows PowerShell:

```powershell
irm https://moez-rd.github.io/ternakdata/install.ps1 | iex
```

The installer asks a few questions, each with a default (press Enter to take it). For this
walkthrough keep the folder and **yes** to the example shop database, and choose **no
login**:

| Question | Default |
|---|---|
| Install folder | `./ternakdata` |
| Include the example shop database | yes |
| Login: none, example Keycloak, or your own OpenID Connect IdP | none |
| Control plane and Keycloak ports | asked only when 8000 or 8180 is taken |

It downloads the compose files into the folder, creates `.env` with random secrets, pulls
the images and starts everything. When it ends it prints the console address and the
**recovery password**, which opens every [backup](./backup.md). Save the password outside this
server now, such as in a password manager: the copy in `.env` is lost with the server.

Open `http://localhost:8000/console/`. Without an identity provider, login is off and you
act as the local platform admin. With the example Keycloak, log in as `alice` / `alice`
(see [Keycloak IdP](/examples/idp-keycloak)).

Later, from the install folder, use plain `docker compose`:

| To | Run |
|---|---|
| Stop | `docker compose stop` |
| Start again | `docker compose up -d` |
| Read the logs | `docker compose logs -f` |
| Upgrade | run the installer again and choose upgrade (keeps your data). With backups on, it [makes one first](./backup.md#before-an-upgrade) |
| Stay on one version | set its tag in `.env` ([Ternakdata version](./configuration.md#ternakdata-version)) |
| Back up | set S3 storage or a folder in `.env`, then `docker compose up -d`: every day from then on ([Backup](./backup.md)) |
| Restore a backup | on another server, [`restore.sh` or `restore.ps1`](./backup.md#restore) |
| Uninstall | `docker compose down -v`, then delete the folder |

The installer is for trying Ternakdata, not for production.

## 2. Create a project and a catalog

1. Click **Create project**, enter name `Sales`, and create it.
2. Inside `Sales`, open **Catalog**, click **+** (Create catalog), enter display name `Lab`
   (name in SQL `lab`), and create it. Ternakdata creates a warehouse in Lakekeeper and a
   dedicated bucket in RustFS.

## 3. Connect and ingest the example database

The example shop database runs inside Docker Compose as `source-postgres` (port `5432`
inside Compose, published on host port `5433`). See [PostgreSQL Source](/examples/source-postgres)
for its schema details and how to simulate incremental changes.

1. Open **Connections** → **Create connection** (PostgreSQL):

   | Field | Value |
   |---|---|
   | Name | `Shop DB` |
   | Host | `source-postgres` |
   | Port | `5432` |
   | Database | `shop` |
   | User | `shop_reader` |
   | Password | `shop-reader-example` |

2. Open **Ingestions** → **Create ingestion**:
   - **Source**: the connection `Shop DB`
   - **Data**: the four tables:

   | Table | Mode | Primary key | Cursor |
   |---|---|---|---|
   | `customers` | `merge` | `id` | `updated_at` |
   | `products` | `replace` | — | — |
   | `orders` | `merge` | `id` | `updated_at` |
   | `order_items` | `merge` | `order_id`, `line_no` | `updated_at` |

   - **Destination**: catalog `Lab`, namespace `shop_raw`. For **Run as**, click
     **New service account** and name it `etl`: the ingestion's runs run as it. A new one
     reaches nothing, so leave **Give etl write on namespace lab.shop_raw** on
     ([Grants](./projects-and-catalogs.md#grants))

3. On the ingestion's page, click **Run**. Once the run finishes (`succeeded`), the four Iceberg tables appear
   in the **Catalog** tree under `lab` → `shop_raw`.

## 4. Query with Spark SQL

Open **SQL editor** in project `sales` and run:

```sql
SELECT status, count(*) AS orders
FROM lab.shop_raw.orders
GROUP BY status
ORDER BY status
```

Tables are always addressed in full: `catalog.namespace.table`.

## 5. Share a query endpoint

1. Open **Data sharing** → **Create endpoint** and name it `Customer orders`, with this
   query:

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

3. For **Run as**, pick or create a service account, such as `reader`: every call runs as it.

4. Create the endpoint. Its page warns that `reader` lacks `read` on the tables: click
   **Give access** for each. Then test it there (**Call it** with `customer = 7`), or call it
   over HTTP. Its page shows the address, with the ids in it:

   ```sh
   curl "http://localhost:8000/api/v1/projects/<project>/endpoints/<endpoint>/data?customer=7&format=csv"
   ```

5. To give it to someone outside the project, create a collection `Partners` under
   **Data sharing** → **Collections**. On its page, click **Add endpoints** and pick
   `Customer orders`, then add the person under **Consumers**. See
   [Data sharing](./data-sharing.md).

## Next steps

- Transform the raw tables with dbt: [Transformations](./transformations.md)
- Schedule ingestions and dbt models: [Jobs & Runs](./jobs-and-runs.md)
- Connect AI agents over MCP or create service account tokens: [AI Agents & MCP](./agents-and-mcp.md)
- Enable login with Keycloak or your own OIDC provider: [Authentication & Users](./authentication.md)
