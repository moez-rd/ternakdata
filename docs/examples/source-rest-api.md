# REST API Source

A stand-in for a system that offers its data over a REST API: a small shop in the `server` config of its [`compose.yaml`](https://github.com/moez-rd/ternakdata/blob/main/examples/source-rest-api/compose.yaml) (Python standard library only). Source files live in [`examples/source-rest-api`](https://github.com/moez-rd/ternakdata/tree/main/examples/source-rest-api).

Ingestions read it with Ternakdata's REST API connection; see [Connections & Ingestions](/ingestion) and [REST API](/connectors/rest_api) for all authentication, pagination and nesting options.

## What it serves

At `http://127.0.0.1:8090/v1`. Every request needs `Authorization: Bearer shop-api-example`.

| Path | Answers | Pages |
|---|---|---|
| `me` | who is calling | one |
| `customers` | 50 customers, each with a nested `address` | `{"data": [...], "next": url}`, 20 a page |
| `products` | 12 products | `{"items": [...], "total": 12}`, by `offset` and `limit` |
| `orders?updated_since=...` | 200 orders changed since then, oldest change first | as customers |
| `orders/{id}/items` | the lines of one order | a plain list |

The data is generated, not random: every start serves the same shop. It lives in memory, so a restart starts it over.

## Run it

In a clone of the repository (see [Development](/development)):

```sh
docker compose -f compose.yaml -f examples/source-rest-api/compose.yaml up -d
```

Or add `examples/source-rest-api/compose.yaml` to `COMPOSE_FILE` in the root `.env`, as [PostgreSQL Source](/examples/source-postgres#run-it) shows. If port 8090 is taken, set `SOURCE_REST_API_PORT` there.

The overlay automatically sets `ALLOW_PRIVATE_SOURCES=true` on the control plane so it and the dlt runner can call `http://source-rest-api:8000/v1` on Docker's private network.

## Load it into a catalog

In the console, in a project with an active catalog:

1. **Connections** → new connection, a REST API:

   | Field | Value |
   |---|---|
   | Base URL | `http://source-rest-api:8000/v1` |
   | Sign in with | Bearer token |
   | Check path | `me` |
   | Token | `shop-api-example` |

   **Check connection** should answer "Connected."

2. **Ingestions** → new ingestion from that connection, into a namespace such as `shop_api_raw`, [run as](/jobs-and-runs#run-as-account) a service account, with these resources. **Try** on each card shows its first page.

   | Name | Path | Data selector | Mode | Primary key | Pages | Incremental |
   |---|---|---|---|---|---|---|
   | `customers` | `customers` | `data` | merge | `id` | Next page URL in the body | |
   | `products` | `products` | `items` | replace | | Offset and limit, total at `total` | |
   | `orders` | `orders` | `data` | merge | `id` | Next page URL in the body | field `updated_at`, parameter `updated_since`, first value `2026-01-01T00:00:00Z` |
   | `order_items` | `orders/{orders.id}/items` | | merge | `_orders_id`, `line_no` | One page only | |

   `order_items` is a child of `orders`: one request per order the run reads, and each line gets the order's id as `_orders_id`. A customer's nested `address` becomes the columns `address__city` and `address__country`; a nested list would become a child table.

3. The form offers to [give](/projects-and-catalogs#grants) that service account `write` on the namespace: leave it on.
4. **Run**. Then, in a catalog `lab`:

   ```sql
   SELECT status, count(*) AS orders FROM lab.shop_api_raw.orders GROUP BY status
   ```

## Make something happen

```sh
curl -X POST -H "Authorization: Bearer shop-api-example" http://127.0.0.1:8090/v1/simulate
```

This adds 10 orders and moves 20 orders one status further. The next run asks only for orders changed since the last one, so it reads about 30 orders and their lines.
