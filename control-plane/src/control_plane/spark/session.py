"""A Spark Connect session that never holds up the other sessions of the process.

The PySpark client shares locks between all sessions of a process, and waits and retries
for minutes while it holds them. Each method here says which one it stays clear of.
"""

from collections.abc import Mapping
from typing import Any

from pyspark.sql.connect.client.retries import DefaultPolicy
from pyspark.sql.connect.session import SparkSession

# Retries while Spark cannot be reached: about 20 seconds in all, not the client's 10 minutes.
MAX_RETRIES = 5


class ConnectSession:
    def __init__(self, url: str, conf: Mapping[str, str]) -> None:
        # A Builder of its own: SparkSession.builder is shared by the whole process. Without
        # `conf`, which it would send while it holds the lock of all builders.
        self._spark = SparkSession.Builder().remote(url).create()
        client = self._spark.client
        # Reattachable queries share one lock and one thread pool, and closing any session
        # shuts that pool down. When garbage collection closes an old session while a query
        # hands work to the pool, every query hangs for good. Fixed in PySpark 4.2, which
        # Iceberg has no runtime for yet.
        client.disable_reattachable_execute()
        client.set_retry_policies([DefaultPolicy(max_retries=MAX_RETRIES)])
        try:
            self._spark.conf._set_all(dict(conf), silent=True)
        except BaseException:
            client.close()
            raise

    def sql(self, sqlQuery: str, args: dict[str, Any] | None = None) -> Any:
        return self._spark.sql(sqlQuery, args=args)

    def interruptAll(self) -> None:
        # One try: a Spark that is gone runs nothing.
        self._spark.client.set_retry_policies([])
        self._spark.interruptAll()

    def stop(self) -> None:
        client = self._spark.client
        client.set_retry_policies([])
        # Before SparkSession.stop(), which releases an open session while it holds the lock
        # that opening any session needs.
        try:
            client.release_session()
        finally:
            client.close()
            self._spark.stop()
