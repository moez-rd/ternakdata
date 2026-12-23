"""One day of the shop's sales by order size.

Reads the shop_raw tables of catalog lab, and overwrites the day in daily_sales, in the
transformation's own catalog and namespace.
With export, it also writes the day as CSV into a volume, with pandas.
"""

from pyspark.sql import functions as F

from bands import size_band
from ternakdata import parameters, spark

# Only used with export: create volume exports in the transformation's catalog first.
EXPORTS = "volume://mart/shop_daily/exports"

day = parameters["day"]  # a datetime.date

orders = spark.table("lab.shop_raw.orders").where(
    (F.to_date("ordered_at") == F.lit(day)) & (F.col("status") != "cancelled")
)
lines = spark.table("lab.shop_raw.order_items")

per_order = (
    orders.join(lines, lines.order_id == orders.id)
    .groupBy(orders.id)
    .agg(
        F.sum("quantity").alias("items"),
        F.sum(F.col("quantity") * F.col("unit_price")).alias("amount"),
    )
    .where(F.col("items") >= parameters["min_items"])
)

daily = (
    per_order.groupBy(size_band("amount").alias("band"))
    .agg(
        F.count("*").alias("orders"),
        F.sum("items").cast("bigint").alias("items"),
        F.sum("amount").cast("decimal(18,2)").alias("revenue"),
    )
    .select(F.lit(day).alias("day"), "band", "orders", "items", "revenue")
)

# A table named without catalog and namespace is in the transformation's own. A run creates no
# namespace, so the code does, in case it is new.
spark.sql(f"CREATE NAMESPACE IF NOT EXISTS {spark.catalog.currentDatabase()}")
spark.sql(
    """
    CREATE TABLE IF NOT EXISTS daily_sales (
        day DATE, band STRING, orders BIGINT, items BIGINT, revenue DECIMAL(18, 2)
    ) USING iceberg PARTITIONED BY (day)
    """
)
daily.writeTo("daily_sales").overwritePartitions()
print(f"{day}: {daily.count()} bands written to daily_sales")

if parameters["export"]:
    path = f"{EXPORTS}/daily-sales-{day}.csv"
    daily.toPandas().to_csv(path, index=False)
    print(f"exported {path}")
