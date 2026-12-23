# Python Shop

Two [jobs](/jobs-and-runs#scripts) with code of their own, on the `shop_raw` orders loaded by
[PostgreSQL Source](/examples/source-postgres): a Python file sums one day of orders by order size
into an Iceberg table of another catalog, then a notebook reports on that day. Source files live in
[`examples/python-shop`](https://github.com/moez-rd/ternakdata/tree/main/examples/python-shop).

What the code gets, and how it runs: [Python Files & Notebooks](/scripts).

## What it does

| File | Does |
|---|---|
| `daily_sales.py` | Reads `lab.shop_raw.orders` and `order_items`, and overwrites the day's partition of `daily_sales` in the job's default catalog and namespace, which it creates if new |
| `bands.py` | `size_band`, a UDF that `daily_sales.py` imports. Spark runs it on its Python workers, in the run container |
| `daily_report.ipynb` | The last week of revenue in a SQL cell, then the day's bands with their share, as a pandas table |

## Set it up

1. Load `shop_raw` into catalog `lab` using [PostgreSQL Source](/examples/source-postgres).
2. In **Catalog**, create a second catalog, `mart`.
3. In **Service accounts**, create `reports`, and [give](/projects-and-catalogs#grants) it `read`
   on `lab` and `write` on `mart`.
4. In **Workspace** › **Shared**, upload the three files into the folder `python/shop`.

## The daily sales

1. **Jobs** → **Create job**:

   | Card | Field | Value |
   |---|---|---|
   | General | Display name | `Daily sales` |
   | What it runs | Kind | **Python file or notebook**, code from **Workspace** |
   | | File | `daily_sales.py` in `python/shop`. The folder to publish follows: `python/shop` |
   | Parameters | `day`, **Date** | `2026-11-10`: the day to sum. The shop has orders from 2026-11-01 to 2026-11-21 |
   | | `min_items`, **Whole number** | `1`: leaves out orders with fewer items |
   | | `export`, **True or false** | `false`: whether to also write the day as CSV into a volume, with pandas |
   | Access | Run as | `reports` |
   | | Default catalog / namespace | `mart` / `shop_daily` |
   | When it runs | | Remove the schedule: you start this job yourself |

2. **Create and publish**, then **Run**. Once the run has succeeded, query:

   ```sql
   SELECT day, band, orders, items, revenue
   FROM mart.shop_daily.daily_sales
   ORDER BY day DESC, band
   ```

3. To sum another day, once: **⋯** → **Run with other values**.

For `export`, first create volume `exports` in `mart.shop_daily` ([Volumes](/volumes#in-the-console)).
The file is then in `volume://mart/shop_daily/exports/`.

## The report notebook

1. Create a second job, with the same service account and default catalog and namespace:

   | Card | Field | Value |
   |---|---|---|
   | General | Display name | `Daily sales report` |
   | What it runs | File | `daily_report.ipynb` in `python/shop` |
   | Parameters | `day`, **Date** | `2026-11-10` |
   | When it runs | | Remove the schedule, then **Add a run after another**: **Job Daily sales** |

2. **Run** the job **Daily sales** again: the report runs once it has succeeded. Open the report's
   run from its **Runs** tab: **Output** has the executed notebook.

For a day that `daily_sales.py` has not written, the last cell fails the run, and the output shows
the notebook up to that cell.

## From Git instead

Pick code from **Git**, with your repository and the file `examples/python-shop/daily_sales.py`.
Each run then takes the latest commit; there is nothing to publish.
