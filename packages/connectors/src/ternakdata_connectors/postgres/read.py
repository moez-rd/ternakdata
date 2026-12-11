"""Reads PostgreSQL tables with dlt's sql_database."""

from dlt.sources import DltSource
from dlt.sources.sql_database import sql_database
from sqlalchemy import URL, create_engine

from ternakdata_connectors.base import Options
from ternakdata_connectors.postgres.models import PostgresSettings, PostgresSource
from ternakdata_connectors.sql import hints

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
