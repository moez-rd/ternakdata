# Example: a Python transformation for the shop

A Python transformation that sums one day of the `shop_raw` orders by order size, with a
UDF, into an Iceberg table of another catalog, and can export the day as CSV into a volume.
A notebook transformation then reports on that day, with a SQL cell and a pandas table.

See [Python Shop](../../docs/examples/python-shop.md) for setup and usage instructions.
