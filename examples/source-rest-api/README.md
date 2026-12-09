# Example: a REST API source

A stand-in for a system that offers its data over a REST API: a small shop, in
[server.py](server.py) (Python standard library only). Pipelines read it with Ternakdata's
REST API connection; see [Connections & Pipelines](../../docs/connections-and-pipelines.md)
for all authentication, pagination and nesting options.

## What it serves

At `http://127.0.0.1:8090/v1`. Every request needs `Authorization: Bearer shop-api-example`.

| Path | Answers | Pages |
|---|---|---|
| `me` | who is calling | one |
| `customers` | 50 customers, each with a nested `address` | `{"data": [...], "next": url}`, 20 a page |
| `products` | 12 products | `{"items": [...], "total": 12}`, by `offset` and `limit` |
| `orders?updated_since=...` | 200 orders changed since then, oldest change first | as customers |
| `orders/{id}/items` | the lines of one order | a plain list |

The data is generated, not random: every start serves the same shop. It lives in memory,
so a restart starts it over.

## Run it

From the repo root:

```sh
docker compose -f compose.yaml -f examples/source-rest-api/compose.yaml up -d
```

Or add `examples/source-rest-api/compose.yaml` to `COMPOSE_FILE` in the root `.env`, as
[source-postgres](../source-postgres/README.md#run-it) shows. If port 8090 is taken, set
`SOURCE_REST_API_PORT` there.

The API is at a private address (127.0.0.1), which the control plane and the runner call
only when `ALLOW_PRIVATE_SOURCES=true` is in `control-plane/.env`.
`bun run setup-env` adds it for development; restart the control plane after.

## Load it into a catalog

In the console, in a project with an active catalog:

1. **Connections** → new connection, a REST API:

   | Field | Value |
   |---|---|
   | Base URL | `http://source-rest-api:8000/v1` (inside compose; `http://127.0.0.1:8090/v1` from the host) |
   | Sign in with | Bearer token |
   | Check path | `me` |
   | Token | `shop-api-example` |

   **Test connection** should answer "Connected."

2. **Pipelines** → new pipeline from that connection, into a namespace such as
   `shop_api_raw`, with these resources. **Try** on each card shows its first page.

   | Name | Path | Data selector | Mode | Primary key | Pages | Incremental |
   |---|---|---|---|---|---|---|
   | `customers` | `customers` | `data` | merge | `id` | Next page URL in the body | |
   | `products` | `products` | `items` | replace | | Offset and limit, total at `total` | |
   | `orders` | `orders` | `data` | merge | `id` | Next page URL in the body | field `updated_at`, parameter `updated_since`, first value `2026-01-01T00:00:00Z` |
   | `order_items` | `orders/{orders.id}/items` | | merge | `_orders_id`, `line_no` | One page only | |

   `order_items` is a child of `orders`: one request per order the run reads, and each
   line gets the order's id as `_orders_id`. A customer's nested `address` becomes the
   columns `address__city` and `address__country`; a nested list would become a child
   table.

3. **Run now**. Then, in a catalog `lab`:

   ```sql
   SELECT status, count(*) AS orders FROM lab.shop_api_raw.orders GROUP BY status
   ```

## Make something happen

```sh
curl -X POST -H "Authorization: Bearer shop-api-example" http://127.0.0.1:8090/v1/simulate
```

adds 10 orders and moves 20 orders one status further. The next run asks only for orders
changed since the last one, so it reads about 30 orders, and their lines.
