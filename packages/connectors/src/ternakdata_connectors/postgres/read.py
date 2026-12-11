"""Reads PostgreSQL tables with dlt's sql_database."""

from typing import Any

import dlt
from dlt.sources import DltSource
from dlt.sources.sql_database import sql_database
from sqlalchemy import URL, create_engine

from ternakdata_connectors.base import Options
from ternakdata_connectors.postgres.models import PostgresSettings, PostgresSource, PostgresTable
from ternakdata_connectors.types import write_disposition

# Seconds to wait for the database to answer a connection.
CONNECT_TIMEOUT = 10


def read(
    settings: PostgresSettings, secret: str | None, source: PostgresSource, options: Options
) -> DltSource:
    dlt_source = sql_database(
        credentials=create_engine(postgres_url(settings, secret)),
        schema=source.db_schema,
        table_names=source.table_names,
        backend="pyarrow",
    )
    for table in source.tables:
        dlt_source.resources[table.name].apply_hints(**hints(table))
    return dlt_source


def postgres_url(settings: PostgresSettings, password: str | None) -> URL:
    # URL.create escapes the password, whatever characters it holds.
    return URL.create(
        "postgresql+psycopg",
        username=settings.user,
        password=password,
        host=settings.host,
        port=settings.port,
        database=settings.database,
        # A wrong host fails in seconds, rather than after the driver's own long wait.
        query={"sslmode": settings.sslmode, "connect_timeout": str(CONNECT_TIMEOUT)},
    )


def hints(table: PostgresTable) -> dict[str, Any]:
    result: dict[str, Any] = {}
    if table.primary_key:
        result["primary_key"] = table.primary_key
    if table.cursor is not None:
        result["incremental"] = dlt.sources.incremental(table.cursor)
    result["write_disposition"] = write_disposition(table.mode)
    return result
