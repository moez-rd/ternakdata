"""Checks a MySQL or MariaDB connection and lists its tables, with PyMySQL in a thread."""

import pymysql
from anyio import to_thread
from pymysql.connections import Connection

from ternakdata_connectors.base import Probe, SourceColumn, SourceError, SourceObject
from ternakdata_connectors.mysql.models import MysqlSettings

# Seconds to wait for the database to accept a connection.
CONNECT_TIMEOUT = 10

# Base tables of the database that the login may see, with their columns in order and the
# primary key's position in each column (NULL: not in the key).
TABLES_SQL = """
SELECT c.TABLE_NAME, c.COLUMN_NAME, c.COLUMN_TYPE, c.IS_NULLABLE = 'YES', k.ORDINAL_POSITION
FROM information_schema.COLUMNS c
JOIN information_schema.TABLES t
  ON t.TABLE_SCHEMA = c.TABLE_SCHEMA AND t.TABLE_NAME = c.TABLE_NAME
LEFT JOIN information_schema.KEY_COLUMN_USAGE k
  ON k.TABLE_SCHEMA = c.TABLE_SCHEMA AND k.TABLE_NAME = c.TABLE_NAME
 AND k.COLUMN_NAME = c.COLUMN_NAME AND k.CONSTRAINT_NAME = 'PRIMARY'
WHERE c.TABLE_SCHEMA = %s AND t.TABLE_TYPE = 'BASE TABLE'
ORDER BY c.TABLE_NAME, c.ORDINAL_POSITION
"""


class MysqlProbe(Probe[MysqlSettings]):
    async def check(self, settings: MysqlSettings, secret: str | None, /) -> None:
        connection = await to_thread.run_sync(_connect, settings, secret)
        await to_thread.run_sync(connection.close)

    async def list_objects(
        self, settings: MysqlSettings, secret: str | None, scope: None, /
    ) -> list[SourceObject]:
        """The tables of the connection's database."""
        return await to_thread.run_sync(_list, settings, secret)


def _list(settings: MysqlSettings, secret: str | None) -> list[SourceObject]:
    connection = _connect(settings, secret)
    try:
        with connection.cursor() as cursor:
            cursor.execute(TABLES_SQL, (settings.database,))
            rows = cursor.fetchall()
    except pymysql.MySQLError as exc:
        raise SourceError(f"Could not list the tables: {exc}") from exc
    finally:
        connection.close()

    columns: dict[str, list[SourceColumn]] = {}
    keys: dict[str, list[tuple[int, str]]] = {}
    for table, column, type_, nullable, position in rows:
        columns.setdefault(table, []).append(SourceColumn(column, type_, bool(nullable)))
        if position is not None:
            keys.setdefault(table, []).append((position, column))
    return [
        SourceObject(name, table_columns, [column for _, column in sorted(keys.get(name, []))])
        for name, table_columns in columns.items()
    ]


def _connect(settings: MysqlSettings, password: str | None) -> Connection:
    where = f"{settings.host}:{settings.port}"
    try:
        return pymysql.connect(
            host=settings.host,
            port=settings.port,
            user=settings.user,
            password=password or "",
            database=settings.database,
            connect_timeout=CONNECT_TIMEOUT,
            **settings.connect_args(),
        )
    except pymysql.OperationalError as exc:
        code = exc.args[0] if exc.args else 0
        if code == 1045:
            raise SourceError(f"{where} refused the user name or password") from None
        if code == 1044 or code == 1049:
            raise SourceError(
                f"{where} has no database '{settings.database}' for this user"
            ) from None
        raise SourceError(f"Could not connect to {where}: {exc.args[-1]}") from None
    except pymysql.MySQLError as exc:
        raise SourceError(f"{where} refused the connection: {exc}") from None
    except OSError as exc:
        raise SourceError(f"Could not connect to {where}: {exc.strerror or exc}") from None
