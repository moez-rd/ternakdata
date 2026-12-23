# MySQL Source

A stand-in operational database — a small online shop on its own MySQL 8.4 server — for testing ingestions and incremental merges. Source files live in [`examples/source-mysql`](https://github.com/moez-rd/ternakdata/tree/main/examples/source-mysql). See [MySQL / MariaDB](/connectors/mysql) for the connector.

## What it sets up

Server `source-mysql`, published at `127.0.0.1:3307` (override with `SOURCE_MYSQL_PORT` in `.env`), database `shop`. The data is the same shop as the [PostgreSQL Source](/examples/source-postgres), generated, so every fresh start has the same rows:

| Table | Rows | Primary key |
|---|---|---|
| `customers` | 50 | `id` |
| `products` | 12 | `id` |
| `orders` | 500 | `id` |
| `order_items` | 1001 | `order_id`, `line_no` |

| Login | Password | Purpose |
|---|---|---|
| `shop_reader` | `shop-reader-example` | Read-only login for Ternakdata connections |
| `root` | `shop-admin-example` | Admin login |

## Run it

In a clone of the repository (see [Development](/development)):

```sh
docker compose -f compose.yaml -f examples/source-mysql/compose.yaml up -d
```

## Load it into a catalog

In a project with an active catalog (for example `lab`):

1. **Connections** → create a MySQL / MariaDB connection (host `source-mysql`, port `3306`, database `shop`, user `shop_reader`, password `shop-reader-example`). Use **Check connection** and **Show tables**.
2. **Ingestions** → new ingestion into namespace `shop_raw`, [run as](/jobs-and-runs#run-as-account) a service account, with the tables as in the [PostgreSQL Source](/examples/source-postgres#load-it-into-a-catalog): `merge` on `id` and `updated_at` for `customers` and `orders`, `replace` for `products`.
3. The form offers to [give](/projects-and-catalogs#grants) that service account `write` on the namespace: leave it on.
4. **Run**, then query `lab.shop_raw.orders`.

## Start over

`docker compose down -v` wipes `source-mysql-data` along with the rest of the stack.
