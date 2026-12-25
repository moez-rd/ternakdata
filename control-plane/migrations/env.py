import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

# Import every feature's models here so Base.metadata knows all tables.
import control_plane.auth.sessions  # noqa: F401
import control_plane.backups.models  # noqa: F401
import control_plane.catalogs.models  # noqa: F401
import control_plane.connections.models  # noqa: F401
import control_plane.environments.models  # noqa: F401
import control_plane.grants.models  # noqa: F401
import control_plane.groups.models  # noqa: F401
import control_plane.ingestions.models  # noqa: F401
import control_plane.issuer.models  # noqa: F401
import control_plane.jobs.models  # noqa: F401
import control_plane.members.models  # noqa: F401
import control_plane.oauth.models  # noqa: F401
import control_plane.orchestrators.models  # noqa: F401
import control_plane.projects.models  # noqa: F401
import control_plane.runs.models  # noqa: F401
import control_plane.scripts.models  # noqa: F401
import control_plane.service_accounts.models  # noqa: F401
import control_plane.sharing.models  # noqa: F401
import control_plane.targets.models  # noqa: F401
import control_plane.transformations.models  # noqa: F401
import control_plane.users.models  # noqa: F401
import control_plane.versions.models  # noqa: F401
import control_plane.volumes.models  # noqa: F401
import control_plane.workspaces.models  # noqa: F401
from control_plane.db import Base
from control_plane.settings import get_settings

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# The URL comes from Settings, not from alembic.ini, so there is one source of truth.
DATABASE_URL = get_settings().database_url


def run_migrations_offline() -> None:
    """Print the migration SQL instead of running it (`alembic upgrade head --sql`)."""
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(DATABASE_URL, poolclass=pool.NullPool)
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
