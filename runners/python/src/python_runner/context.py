"""The run as its code sees it, in the process that runs the main file
(python_runner.execute): its parameters, its run token, and its Spark, started the first
time the code asks for it.

The runner writes the RunContext to a file and names it in TERNAKDATA_RUN_CONTEXT, which
processes the code starts inherit: a Python worker of Spark reads the parameters there.
"""

import atexit
import logging
import os
import threading
from collections.abc import Mapping
from contextlib import ExitStack
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from python_runner.spec import RunContext
from python_runner.tokens import RunToken

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

CONTEXT_VARIABLE = "TERNAKDATA_RUN_CONTEXT"

logger = logging.getLogger(__name__)


class NotInARun(RuntimeError):
    """The code runs outside a run of a Python file or a notebook."""


class Run:
    def __init__(self, context: RunContext) -> None:
        self.context = context
        self.parameters: Mapping[str, str | int | float | bool | date] = MappingProxyType(
            {parameter.name: parameter.python_value() for parameter in context.parameters}
        )
        self._lock = threading.Lock()
        self._session: SparkSession | None = None
        self._stack = ExitStack()
        self._token: RunToken | None = None

    def keep_token(self) -> RunToken:
        """The run token, renewed from now on, as the code may need it at any time."""
        with self._lock:
            if self._token is None:
                self._token = RunToken(self.context.auth, self._renewed)
                self._token.start()
            return self._token

    def token(self, catalog: str) -> RunToken:
        """The run token, to use for a catalog. Raises PermissionError when the run does not
        have that catalog."""
        if catalog not in {given.name for given in self.context.spark.catalogs}:
            raise PermissionError(
                f"The run has no catalog {catalog}: it has those of its project that were "
                "active when it started"
            )
        return self.keep_token()

    def spark(self) -> SparkSession:
        """The run's Spark session, started the first time it is asked for."""
        token = self.keep_token()
        with self._lock:
            if self._session is None:
                self._session = self._start_spark(token.value)
            return self._session

    def close(self) -> None:
        """Stops Spark, if it started, and the renewal of the token."""
        with self._lock:
            session, self._session = self._session, None
            try:
                if session is not None:
                    session.stop()
            finally:
                self._stack.close()
                token, self._token = self._token, None
        if token is not None:
            token.stop()

    def _start_spark(self, token: str) -> SparkSession:
        from pyspark.sql import SparkSession

        from python_runner.local_spark import local_spark

        logger.info("starting the run's Spark")
        remote = self._stack.enter_context(local_spark())
        # SparkSession.builder.getOrCreate() in the code, or a library, finds it too.
        os.environ["SPARK_REMOTE"] = remote
        conf: dict[str, Any] = session_conf(self.context, token)
        return SparkSession.builder.remote(remote).config(map=conf).getOrCreate()

    def _renewed(self, token: str) -> None:
        """Hands a renewed token to Spark, which loads a catalog with the token of that
        moment, and renews it itself from then on."""
        with self._lock:
            if self._session is None:
                return
            try:
                for catalog in self.context.spark.catalogs:
                    self._session.conf.set(token_setting(catalog.name), token)
            except Exception as error:
                # The token is renewed all the same; the next renewal tries again.
                logger.warning("could not hand the renewed run token to Spark: %s", error)


def session_conf(context: RunContext, token: str) -> dict[str, str]:
    """The Spark session's settings: the run's catalogs, each with `token`, the run token of
    this moment, and which catalog and namespace a table named without them is in, when it has
    them. Without, the server's own default catalog refuses such a name (local_spark)."""
    spark = context.spark
    conf = {
        # Files of the catalogs' volumes, as volume://<catalog>/…, with the run token.
        "spark.ternakdata.volume-signer.uri": spark.volume_signer_uri,
        # A new volume:// file system for each use, with the token of that moment.
        "fs.volume.impl.disable.cache": "true",
    }
    for catalog in spark.catalogs:
        prefix = f"spark.sql.catalog.{catalog.name}"
        conf |= {
            prefix: "org.apache.iceberg.spark.SparkCatalog",
            f"{prefix}.type": "rest",
            f"{prefix}.uri": catalog.uri,
            f"{prefix}.warehouse": catalog.warehouse,
            # The object storage has no STS: Lakekeeper signs each file request.
            f"{prefix}.header.X-Iceberg-Access-Delegation": "remote-signing",
            # DROP TABLE … PURGE: Lakekeeper deletes the files. Spark would drop the table first,
            # and Lakekeeper signs nothing for a table that is gone.
            f"{prefix}.rest-catalog-purge": "true",
            # The run token. Iceberg renews it before it expires by exchanging it (RFC 8693)
            # at the control plane, for the catalog and for the requests Lakekeeper signs.
            token_setting(catalog.name): token,
            f"{prefix}.oauth2-server-uri": context.auth.exchange_url,
        }
    if spark.default_catalog is not None and spark.default_namespace is not None:
        conf |= {
            "spark.sql.defaultCatalog": spark.default_catalog,
            # Not created here: the run's account may have no right to.
            f"spark.sql.catalog.{spark.default_catalog}.default-namespace": spark.default_namespace,
        }
    return conf


def token_setting(catalog: str) -> str:
    """The session setting that holds a catalog's token, read when Spark loads the catalog."""
    return f"spark.sql.catalog.{catalog}.token"


_run: Run | None = None
_run_lock = threading.Lock()


def current() -> Run:
    """The run this process belongs to. Raises NotInARun outside one."""
    global _run
    with _run_lock:
        if _run is None:
            path = os.environ.get(CONTEXT_VARIABLE)
            if not path:
                raise NotInARun(
                    "ternakdata gives the Spark and the parameters of a run: it works in a "
                    "run of a Python file or a notebook only"
                )
            context = RunContext.model_validate_json(Path(path).read_text(encoding="utf-8"))
            _run = Run(context)
            atexit.register(_run.close)
        return _run
