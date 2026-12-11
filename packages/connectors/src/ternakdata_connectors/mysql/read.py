"""Reads MySQL tables with dlt's sql_database."""

from dlt.sources import DltSource
from dlt.sources.sql_database import sql_database
from sqlalchemy import URL, create_engine

from ternakdata_connectors.base import Options
from ternakdata_connectors.mysql.models import MysqlSettings, MysqlSource
from ternakdata_connectors.sql import hints

# Seconds to wait for the database to answer a connection.
CONNECT_TIMEOUT = 10


def read(
    settings: MysqlSettings, secret: str | None, source: MysqlSource, options: Options
) -> DltSource:
    engine = create_engine(
        mysql_url(settings, secret),
        connect_args={"connect_timeout": CONNECT_TIMEOUT, **settings.connect_args()},
    )
    dlt_source = sql_database(
        credentials=engine,
        schema=settings.database,
        table_names=source.table_names,
        backend="pyarrow",
    )
    for table in source.tables:
        dlt_source.resources[table.name].apply_hints(**hints(table))
    return dlt_source


def mysql_url(settings: MysqlSettings, password: str | None) -> URL:
    # URL.create escapes the password, whatever characters it holds.
    return URL.create(
        "mysql+pymysql",
        username=settings.user,
        password=password,
        host=settings.host,
        port=settings.port,
        database=settings.database,
    )
