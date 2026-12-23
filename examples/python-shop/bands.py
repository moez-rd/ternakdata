"""Order size bands. Spark runs the UDF on its Python workers, inside the run container,
where this file's folder is on the path too.

Its type is StringType(), not "string": a worker that imports this module has no session to
read a type written as text with.
"""

from decimal import Decimal

from pyspark.sql.functions import udf
from pyspark.sql.types import StringType


@udf(StringType())
def size_band(amount: Decimal | None) -> str | None:
    if amount is None:
        return None
    if amount < 200_000:
        return "small"
    if amount < 800_000:
        return "medium"
    return "large"
