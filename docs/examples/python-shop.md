# Python Shop

Sums one day of the `shop_raw` orders loaded by [PostgreSQL Source](/examples/source-postgres)
by order size, into an Iceberg table of another catalog. Source files live in
[`examples/python-shop`](https://github.com/moez-rd/ternakdata/tree/main/examples/python-shop).

How Python transformations run, and what the code gets: [Transformations](/transformations#python).

## What it does

| File | Does |
|---|---|
| `daily_sales.py` | The main file. Reads `lab.shop_raw.orders` and `order_items`, and overwrites the day's partition of `daily_sales` in the transformation's catalog and namespace, which it creates if new |
| `bands.py` | `size_band`, a UDF that Spark runs on its Python workers, in the run container |
| `daily_report.ipynb` | A notebook transformation: the last week of revenue in a SQL cell, then the day's bands with their share, as a pandas table ([Notebooks](/transformations#notebooks)) |

| Parameter | Type | Default | Meaning |
|---|---|---|---|
| `day` | `date` | none | The day to sum |
| `min_items` | `integer` | `1` | Leaves out orders with fewer items |
| `export` | `boolean` | `false` | Also writes the day as CSV to `volume://mart/shop_daily/exports/`, with pandas |

## Run it

1. Load `shop_raw` into catalog `lab` using [PostgreSQL Source](/examples/source-postgres),
   and create a second catalog, `mart`.
2. In **Workspace** › **Shared**, upload `daily_sales.py` and `bands.py` into a folder such
   as `python/shop`.
3. In **Transformations** → **Create transformation**:

   | Field | Value |
   |---|---|
   | Kind | Python |
   | Code | Workspace **Shared**, folder `python/shop`, main file `daily_sales.py` |
   | Parameters | The three above |
   | Catalog / Default namespace | `mart` / `shop_daily` |
   | Run as | a service account; **New service account** creates one |

4. [Give](/projects-and-catalogs#grants) that service account `read` on `lab` and `write` on `mart`.
5. **Publish**, then **⋯** → **Run with parameters…**, with a day of the shop's orders.
   Then query:

   ```sql
   SELECT day, band, orders, items, revenue
   FROM mart.shop_daily.daily_sales
   ORDER BY day DESC, band
   ```

For `export`, first create volume `exports` in `mart.shop_daily`
([Volumes](/volumes#in-the-console)).

### The report notebook

Upload `daily_report.ipynb` beside the others, then create a second transformation:

| Field | Value |
|---|---|
| Kind | Notebook |
| Code | Workspace **Shared**, folder `python/shop`, main file `daily_report.ipynb` |
| Parameters | `day`, `date` |
| Catalog / Default namespace | `mart` / `shop_daily` |
| Run as | The same account |

Publish, run it for a day `daily_sales.py` has written, and open the run's **Output** tab.
For a day with no sales, its last cell fails the run; the Output tab shows the notebook up
to that cell.

From Git instead, set the code to the repository and the main file to
`examples/python-shop/daily_sales.py`. A [job](/jobs-and-runs) can run it every day with
`day` set.

To run the Python runner standalone without the control plane, see
[`runners/python`](https://github.com/moez-rd/ternakdata/tree/main/runners/python).
