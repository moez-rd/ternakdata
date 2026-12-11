"""Checks a PostgreSQL connection and lists its tables, with asyncpg."""

import ssl

import asyncpg

from ternakdata_connectors.base import Probe, SourceColumn, SourceError, SourceObject
from ternakdata_connectors.postgres.models import PostgresSettings

# Seconds to wait for the database to accept a connection.
CONNECT_TIMEOUT = 10

# Ordinary and partitioned tables in a schema that the login may read, with their
# columns in order and the primary key's columns in key order.
TABLES_SQL = """
SELECT c.relname AS table_name,
       a.attname AS column_name,
       format_type(a.atttypid, a.atttypmod) AS column_type,
       NOT a.attnotnull AS nullable,
       array_position(pk.indkey::int2[], a.attnum) AS key_position
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped
LEFT JOIN pg_index pk ON pk.indrelid = c.oid AND pk.indisprimary
WHERE n.nspname = $1
  AND c.relkind IN ('r', 'p')
  AND has_table_privilege(c.oid, 'SELECT')
ORDER BY c.relname, a.attnum
"""


class PostgresProbe(Probe[PostgresSettings]):
    async def check(self, settings: PostgresSettings, secret: str | None) -> None:
        connection = await _connect(settings, secret)
        await connection.close()

    async def list_objects(
        self, settings: PostgresSettings, secret: str | None, scope: str
    ) -> list[SourceObject]:
        """The tables of the schema `scope`."""
        connection = await _connect(settings, secret)
        try:
            rows = await connection.fetch(TABLES_SQL, scope)
        except asyncpg.PostgresError as exc:
            raise SourceError(f"Could not list the tables: {exc}") from exc
        finally:
            await connection.close()

        columns: dict[str, list[SourceColumn]] = {}
        keys: dict[str, list[tuple[int, str]]] = {}
        for row in rows:
            name = row["table_name"]
            columns.setdefault(name, []).append(
                SourceColumn(row["column_name"], row["column_type"], row["nullable"])
            )
            if row["key_position"] is not None:
                keys.setdefault(name, []).append((row["key_position"], row["column_name"]))
        return [
            SourceObject(name, table_columns, [column for _, column in sorted(keys.get(name, []))])
            for name, table_columns in columns.items()
        ]


async def _connect(settings: PostgresSettings, password: str | None) -> asyncpg.Connection:
    where = f"{settings.host}:{settings.port}"
    try:
        return await asyncpg.connect(
            host=settings.host,
            port=settings.port,
            user=settings.user,
            password=password,
            database=settings.database,
            ssl=settings.sslmode,
            timeout=CONNECT_TIMEOUT,
        )
    except TimeoutError:
        raise SourceError(f"{where} did not answer within {CONNECT_TIMEOUT} seconds") from None
    except asyncpg.InvalidPasswordError:
        raise SourceError(f"{where} refused the user name or password") from None
    except asyncpg.InvalidCatalogNameError:
        raise SourceError(f"{where} has no database '{settings.database}'") from None
    except asyncpg.PostgresError as exc:
        raise SourceError(f"{where} refused the connection: {exc}") from None
    except ssl.SSLError as exc:
        raise SourceError(f"TLS with {where} failed: {exc.reason or exc}") from None
    except OSError as exc:
        # DNS failures and refused connections.
        raise SourceError(f"Could not connect to {where}: {exc.strerror or exc}") from None
