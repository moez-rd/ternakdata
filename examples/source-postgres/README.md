# Example: a PostgreSQL source

Ternak Data ingests from databases that belong to someone else: an online shop, a
billing system, a university's student records. This example runs a stand-in for one,
a small shop on PostgreSQL, so pipelines have something to read from.

It is its own PostgreSQL server, apart from the platform's. Ternak Data only reads from
it, with a login that can change nothing.

## What it sets up

Server `source-postgres`, at `127.0.0.1:5433`, database `shop`, schema `public`:

| Table | Rows | Primary key | Changes over time |
|---|---|---|---|
| `customers` | 50 | `id` | `updated_at` |
| `products` | 12 | `id` | `updated_at` |
| `orders` | 500 | `id` | `updated_at`, and `status` moves from placed to delivered or cancelled |
| `order_items` | 1001 | `order_id`, `line_no` | `updated_at` |

The data is generated, not random: every fresh start has exactly the same rows.

Two logins, both public:

| Login | Password | For |
|---|---|---|
| `shop_reader` | `shop-reader-example` | Ternak Data. Reads every table, including tables added later; changes nothing |
| `postgres` | `shop-admin-example` | You, to look around or change the data |

## Run it

From the repo root:

```sh
docker compose -f compose.yaml -f examples/source-postgres/compose.yaml up -d
```

To make plain `docker compose` commands (and `bun run infra:*`) include it, add this to
the root `.env`. With the Keycloak example as well, list both:

```sh
COMPOSE_FILE=compose.yaml:examples/source-postgres/compose.yaml
# or
COMPOSE_FILE=compose.yaml:examples/idp-keycloak/compose.yaml:examples/source-postgres/compose.yaml
```

If port 5433 is taken, set `SOURCE_POSTGRES_PORT` in the root `.env`.

## Load it into a catalog

In the console, in a project with an active catalog:

1. **Connections** → new connection, PostgreSQL:

   | Field | Value |
   |---|---|
   | Host | `127.0.0.1` |
   | Port | `5433` |
   | Database | `shop` |
   | User | `shop_reader` |
   | Password | `shop-reader-example` |

   **Test connection** should answer "Connected.", and **Show tables** should list the
   four tables.

2. **Pipelines** → new pipeline from that connection, into a namespace such as
   `shop_raw`, with these tables. The console reads the primary keys from the source;
   pick the mode and the cursor:

   | Table | Mode | Primary key | Cursor |
   |---|---|---|---|
   | `customers` | merge | `id` | `updated_at` |
   | `products` | replace | | |
   | `orders` | merge | `id` | `updated_at` |
   | `order_items` | merge | `order_id`, `line_no` | `updated_at` |

3. **Run now**. The first run copies every row. The tables then show under the catalog,
   and can be queried by their full name. In a catalog `lab`, for example:

   ```sql
   SELECT status, count(*) AS orders FROM lab.shop_raw.orders GROUP BY status ORDER BY status
   ```

The host is `127.0.0.1` because the runner runs on the host and reaches the server at
its published port. A runner inside the compose network would use
`source-postgres:5432` instead.

## Make something happen

`changes.sql` adds 10 orders, moves 20 orders one status further, and moves one customer
to another city. Run it as often as you like:

```sh
docker compose exec source-postgres psql -U postgres -d shop -f /examples/changes.sql
```

The next pipeline run then writes only what changed: about 1 customer, 30 orders and
15 order lines. `products` is copied in full every time, since it is replaced.

To look around yourself:

```sh
docker compose exec source-postgres psql -U postgres -d shop
```

## Start over

The data lives in the `source-postgres-data` volume, so `docker compose down -v` wipes
it together with the rest of the platform. The next `up` loads the same shop again.
