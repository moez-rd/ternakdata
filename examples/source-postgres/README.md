# Example: a PostgreSQL source

Ternakdata ingests from databases that belong to someone else: an online shop, a
billing system, a university's student records. This example runs a stand-in for one,
a small shop on PostgreSQL, so pipelines have something to read from.

It is its own PostgreSQL server, apart from the platform's. Ternakdata only reads from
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
| `shop_reader` | `shop-reader-example` | Ternakdata. Reads every table, including tables added later; changes nothing |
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

The orchestrator runs inside compose, where the server is `source-postgres:5432`, while
the control plane on the host reaches `127.0.0.1:5433` for **Test connection** and **Show
tables**. Use `source-postgres` (`5432`) once the control plane runs in compose too (or
add `127.0.0.1 source-postgres` to the host's hosts file and publish port `5432`).

## Share it through a data endpoint

A data endpoint is a fixed query with named parameters that a project publishes. Its
members call it, and so does anyone the project's owners share it with, without
becoming a member and without seeing the query or anything else of the project. Every
call runs the query on Spark, so it always reads the latest data.

1. **Endpoints** → new endpoint, named `Customer orders` (slug `customer-orders`), with
   this query:

   ```sql
   SELECT o.id, o.status, CAST(o.ordered_at AS DATE) AS day,
          SUM(i.quantity * i.unit_price) AS total
   FROM lab.shop_raw.orders o JOIN lab.shop_raw.order_items i ON i.order_id = o.id
   WHERE o.customer_id = :customer AND CAST(o.ordered_at AS DATE) >= :since
   GROUP BY o.id, o.status, CAST(o.ordered_at AS DATE)
   ORDER BY o.id
   ```

   **Add :customer, :since from the query** adds a row for each parameter. Give them a
   type, and a default for those that may be left out:

   | Parameter | Type | Default |
   |---|---|---|
   | `customer` | Whole number | |
   | `since` | Date | `2000-01-01` |

   The types are text, whole number, number, true or false, and date. A caller's value
   is always bound as a value of that type, never pasted into the query, so it cannot
   change what the query does. A parameter cannot stand for a table or a column name.

2. On the endpoint's page, **Call it** with `customer` 7. The same card shows the URL
   to call it from elsewhere, and **Open as CSV**.

3. To share it, an owner adds people by email, or service accounts by name, under
   **Consumers**. People find it under **Shared with me** in the console. An app calls it
   with a token: see [below](#call-it-with-a-ternakdata-token).

Through the API, a call is a GET, with a value for each parameter in the query string:

```text
GET /api/v1/projects/sales/endpoints/customer-orders/data?customer=7&since=2026-11-01
```

| In the query string | Means |
|---|---|
| `<parameter>=<value>` | As text: `42`, `12.5`, `true`, `2026-12-31` |
| `limit=<n>` | Return at most n rows, but never more than the endpoint's most rows |
| `format=csv` | CSV with a header row, instead of JSON |

JSON comes as `{"columns": [{"name", "type"}], "rows": [[...]], "truncated": false}`,
with decimals and dates as strings. `truncated` (or the `X-Result-Truncated` header for
CSV) says there were more rows than were returned. A missing or wrong value gets 400,
with a message that says which parameter and what it expects.

### Call it with a Ternakdata token

For an app, a job or an AI agent. It works without an IdP too.

1. **Service accounts** → **New service account**, named `finance-dashboard`. Only
   platform admins see this page.
2. On its page, **Create token**. Copy the token: it is shown only once.
3. On the endpoint's page, an owner adds the service account `finance-dashboard` under
   **Consumers**. To give it the whole project instead, add it under **Members**.
4. Call the endpoint with the token:

   ```sh
   TOKEN=tdk_...
   curl -H "Authorization: Bearer $TOKEN"      'http://127.0.0.1:8000/api/v1/projects/sales/endpoints/customer-orders/data?customer=7'
   ```

   `GET /api/v1/endpoints` lists what is shared with it. The MCP server at `/mcp` takes
   the same token.

Revoking the token on the service account's page stops it at once. Each app should get its
own token, so you can revoke one without the others.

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
