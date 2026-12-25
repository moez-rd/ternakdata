"""The SQL that the migration makes the backup service's tables with, for the service's own tests
(backup/tests/tables.sql). They have a PostgreSQL, but not the control plane.

Write it again with `bun run backup:tables`; a test fails when it is out of date."""

import importlib.util
import io
from pathlib import Path
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations

from control_plane.db import Base

ROOT = Path(__file__).parents[3]
FILE = ROOT / "backup" / "tests" / "tables.sql"
MIGRATION = ROOT / "control-plane" / "migrations" / "versions" / "0001_initial.py"


def migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("initial", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def render() -> str:
    written = io.StringIO()
    context = MigrationContext.configure(
        dialect_name="postgresql",
        # For the names of constraints.
        opts={"as_sql": True, "output_buffer": written, "target_metadata": Base.metadata},
    )
    with Operations.context(context):
        migration().upgrade()
    statements = [part.strip() for part in written.getvalue().split(";\n\n")]
    ours = [part for part in statements if "backup_history" in part or "backup_service" in part]
    lines = "\n".join(line.rstrip() for line in ";\n\n".join(ours).splitlines())
    return (
        f"-- Written by `bun run backup:tables`, from the control plane's migration.\n\n{lines};\n"
    )


if __name__ == "__main__":
    FILE.write_text(render(), encoding="utf-8", newline="\n")
