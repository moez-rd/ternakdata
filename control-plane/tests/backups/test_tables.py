"""The tables of the backup service, as the migration makes them."""

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection, text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.backups.tables import FILE, migration, render


def test_the_backup_services_tests_use_the_same_tables() -> None:
    assert FILE.read_text(encoding="utf-8") == render(), "Run `bun run backup:tables`"


@pytest.mark.anyio
async def test_the_role_backup_reaches_these_tables_and_no_other(session: AsyncSession) -> None:
    connection = await session.connection()
    # All of it is rolled back after the test, the role too.
    await connection.execute(text("CREATE SCHEMA migrated"))
    await connection.execute(text("SET LOCAL search_path TO migrated"))
    await connection.execute(
        text(
            "DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'backup') THEN "
            "CREATE ROLE backup; END IF; END $$"
        )
    )

    def migrate(connection: Connection) -> None:
        with Operations.context(MigrationContext.configure(connection)):
            migration().upgrade()

    await connection.run_sync(migrate)

    rights = await connection.execute(
        text(
            "SELECT relname, string_agg(privilege, ' ' ORDER BY privilege) "
            "FROM pg_class CROSS JOIN unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', "
            "'TRUNCATE', 'REFERENCES', 'TRIGGER']) AS privilege "
            "WHERE relnamespace = 'migrated'::regnamespace AND relkind IN ('r', 'v', 'p') "
            "AND has_table_privilege('backup', pg_class.oid, privilege) GROUP BY relname"
        )
    )
    assert {name: given for name, given in rights} == {
        "backup_history": "DELETE INSERT SELECT UPDATE",
        "backup_service": "INSERT SELECT UPDATE",
    }
