"""The run as its code sees it, in the process that runs the main file
(python_runner.execute): its parameters, its run tokens, and its Spark, started the first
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
from functools import partial
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

from python_runner.spec import RunContext, Spark
from python_runner.tokens import RunToken

if TYPE_CHECKING:
    from pyspark.sql import SparkSession

CONTEXT_VARIABLE = "TERNAKDATA_RUN_CONTEXT"

logger = logging.getLogger(__name__)


class NotInARun(RuntimeError):
    """The code runs outside a run of a Python transformation."""


class Run:
    def __init__(self, context: RunContext) -> None:
        self.context = context
        self.parameters: Mapping[str, str | int | float | bool | date] = MappingProxyType(
            {parameter.name: parameter.python_value() for parameter in context.parameters}
        )
        self._lock = threading.Lock()
        self._session: SparkSession | None = None
        self._stack = ExitStack()
        self._tokens: dict[str, RunToken] = {}

    def keep_tokens(self) -> None:
        """Keeps the run tokens renewed from now on, as the code may need them at any time."""
        with self._lock:
            if self._tokens:
                return
            for catalog in self.context.spark.catalogs:
                token = RunToken(catalog.auth, partial(self._renewed, catalog.name))
                token.start()
                self._tokens[catalog.name] = token

    def token(self, catalog: str) -> RunToken:
        """The run token of a catalog, as renewed now. Raises PermissionError when the run
        has no token for it."""
        self.keep_tokens()
        try:
            return self._tokens[catalog]
        except KeyError:
            raise PermissionError(
                f"The run has no catalog {catalog}: name it in the transformation's "
                "catalogs it reads or writes"
            ) from None

    def spark(self) -> SparkSession:
        """The run's Spark session, started the first time it is asked for."""
        self.keep_tokens()
        with self._lock:
            if self._session is None:
                self._session = self._start_spark()
            return self._session

    def close(self) -> None:
        """Stops Spark, if it started, and the renewal of the tokens."""
        with self._lock:
            session, self._session = self._session, None
            try:
                if session is not None:
                    session.stop()
            finally:
                self._stack.close()
                tokens, self._tokens = list(self._tokens.values()), {}
        for token in tokens:
            token.stop()

    def _start_spark(self) -> SparkSession:
        from pyspark.sql import SparkSession

        from python_runner.local_spark import local_spark

        logger.info("starting the run's Spark")
        remote = self._stack.enter_context(local_spark())
        # SparkSession.builder.getOrCreate() in the code, or a library, finds it too.
        os.environ["SPARK_REMOTE"] = remote
        tokens = {name: token.value for name, token in self._tokens.items()}
        conf: dict[str, Any] = session_conf(self.context.spark, tokens)
        session = SparkSession.builder.remote(remote).config(map=conf).getOrCreate()
        # A table named without a namespace lands in the default one, which may be new.
        spark = self.context.spark
        session.sql(
            f"CREATE NAMESPACE IF NOT EXISTS `{spark.default_catalog}`.`{spark.default_namespace}`"
        )
        return session

    def _renewed(self, catalog: str, token: str) -> None:
        """Hands a renewed token to Spark, which loads a catalog with the token of that
        moment, and renews it itself from then on."""
        with self._lock:
            if self._session is None:
                return
            try:
                self._session.conf.set(token_setting(catalog), token)
            except Exception as error:
                # The token is renewed all the same; the next renewal tries again.
                logger.warning(
                    "could not hand the renewed token of %s to Spark: %s", catalog, error
                )


def session_conf(spark: Spark, tokens: Mapping[str, str]) -> dict[str, str]:
    """The Spark session's settings: the run's catalogs, with `tokens` by catalog, and
    which catalog and namespace a table named without them is in."""
    conf = {
        "spark.sql.defaultCatalog": spark.default_catalog,
        # Files of the catalogs' volumes, as volume://<catalog>/…, with their run tokens.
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
            # The run token. Iceberg renews it before it expires by exchanging it (RFC 8693)
            # at the control plane, for the catalog and for the requests Lakekeeper signs.
            token_setting(catalog.name): tokens[catalog.name],
            f"{prefix}.oauth2-server-uri": catalog.auth.exchange_url,
        }
    conf[f"spark.sql.catalog.{spark.default_catalog}.default-namespace"] = spark.default_namespace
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
                    "run of a Python transformation only"
                )
            context = RunContext.model_validate_json(Path(path).read_text(encoding="utf-8"))
            _run = Run(context)
            atexit.register(_run.close)
        return _run
