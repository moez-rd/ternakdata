# Example: jobs with a Python file and a notebook for the shop

A job whose Python file sums one day of the `shop_raw` orders by order size, with a UDF, into an
Iceberg table of another catalog, and can export the day as CSV into a volume. A second job then
runs a notebook that reports on that day, with a SQL cell and a pandas table.

The jobs' service account needs two [grants](../../docs/projects-and-catalogs.md#grants): `read` on the catalog of `shop_raw` and `write` on the one the table goes into.

See [Python Shop](../../docs/examples/python-shop.md) for setup and usage instructions.
