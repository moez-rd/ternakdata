# Python Ingestion

A dlt source written in Python that reads the shop of [REST API Source](/examples/source-rest-api):
its customers, and only the orders changed since the last run. Source files live in
[`examples/python-ingestion`](https://github.com/moez-rd/ternakdata/tree/main/examples/python-ingestion).

How Python ingestions run, and what the code gets: [Python ingestions](/ingestion#python-ingestions).

## What it does

`shop.py` defines `source(settings, secret)`, a `@dlt.source` with two resources:

| Resource | Mode | Reads |
|---|---|---|
| `customers` | merge on `id` | Every page of `customers` |
| `orders` | merge on `id` | `orders?updated_since=` the latest `updated_at` loaded, kept by `dlt.sources.incremental` |

It sends the connection's secret as a bearer token, and takes the API's address from the
connection's `base_url` value.

## Run it

1. Start [REST API Source](/examples/source-rest-api#run-it).
2. **Connections** → new connection, **Custom**:

   | Field | Value |
   |---|---|
   | Values | `base_url` = `http://source-rest-api:8000/v1` |
   | Secret | `shop-api-example` |

3. In **Workspace** › **Shared**, upload `shop.py` into a folder such as `ingest/shop`.
4. **Ingestions** → **Create ingestion**:

   | Field | Value |
   |---|---|
   | Reads from | Python code |
   | Connection | the custom connection |
   | Workspace | **Shared** |
   | Folder | `ingest/shop` |
   | Main file | `shop.py` |
   | Function | `source` |
   | Catalog / Namespace | `lab` / `shop_py_raw` |
   | Run as | a service account; **New service account** creates one |

5. The form offers to [give](/projects-and-catalogs#grants) that service account `write` on the namespace: leave it on.
6. **Publish**, then **Run**. The first run loads 50 customers and 200 orders; the next
   loads again only the orders changed since. Then query:

   ```sql
   SELECT status, count(*) AS orders
   FROM lab.shop_py_raw.orders
   GROUP BY status
   ```
