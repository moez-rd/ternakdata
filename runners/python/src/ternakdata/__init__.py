"""What a run of a Python transformation gives its code.

    from ternakdata import parameters, spark

    day = parameters["day"]               # a datetime.date, for a date parameter
    orders = spark.table("raw.shop.orders")

`spark` is a Spark Connect session on the catalogs the transformation reads and writes,
on a Spark of the run's own, which starts in the run's container when the code first
asks for `spark`. `parameters` holds every parameter of the run, given or by default, as
str, int, float, bool or datetime.date.

Files of the catalogs' volumes are volume://<catalog>/<namespace>/<volume>/<path>, for
Spark and for anything that opens paths with fsspec, such as pandas.
"""

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping
    from datetime import date

    from pyspark.sql import SparkSession

    spark: SparkSession
    parameters: Mapping[str, str | int | float | bool | date]

__all__ = ["parameters", "spark"]


def __getattr__(name: str) -> Any:
    from python_runner.context import current

    if name == "spark":
        return current().spark()
    if name == "parameters":
        return current().parameters
    raise AttributeError(f"module 'ternakdata' has no attribute {name!r}")
