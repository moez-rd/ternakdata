"""Guarded read-only SQL checking and execution on a project's active catalogs.

Checked before the engine sees the query, because the engine session holds a token
for the project's catalogs: a statement that changes the session (SET), writes data, or
reaches outside the project's catalogs must never get there. Files are read by path only
in the volumes of those catalogs, as binaryFile.`volume://<catalog>/…`.
Parsed once with sqlglot, in Spark's dialect.
"""

import uuid
from collections.abc import Collection, Iterator, Mapping

import sqlglot
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlglot import exp
from sqlglot.errors import ParseError

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import InvalidRequestError
from control_plane.grants.access import reader
from control_plane.grants.losses import LossWaitsError, loss_waits
from control_plane.issuer.subjects import ProjectSubject
from control_plane.paths import InvalidPathError
from control_plane.ports import (
    QueryArg,
    QueryCatalog,
    QueryEngine,
    QueryResult,
    TableNotFoundError,
    UnknownCatalogError,
)
from control_plane.volumes.paths import SCHEME, VolumePath

# Spark functions that call Java methods on the engine's server.
FORBIDDEN_FUNCTIONS = frozenset({"reflect", "java_method", "try_reflect"})
# Spark's file formats that read files by path, as <format>.`volume://…` (lower case).
FILE_FORMATS = frozenset({"binaryfile", "csv", "json", "orc", "parquet", "text", "xml"})
# What Iceberg reads of a table by a name after its own, <catalog>.<namespace>.<table>.<name>:
# its metadata tables and changes, and by prefix a branch, tag, snapshot or time.
TABLE_SELECTORS = frozenset(
    {
        "all_data_files",
        "all_delete_files",
        "all_entries",
        "all_files",
        "all_manifests",
        "changes",
        "data_files",
        "delete_files",
        "entries",
        "files",
        "history",
        "manifests",
        "metadata_log_entries",
        "partitions",
        "position_deletes",
        "refs",
        "snapshots",
    }
)
TABLE_SELECTOR_PREFIXES = ("at_timestamp_", "branch_", "snapshot_id_", "tag_")


class QueryNotAllowedError(InvalidRequestError):
    pass


# Unqualified table names also fail here before reaching Spark's table-existence check.
def check_query(sql: str, catalogs: Collection[str]) -> set[str]:
    """Validate `sql` in one pass and return the names of its named parameters (`:name`).

    Raises QueryNotAllowedError unless `sql` is one query that reads only `catalogs`,
    with no forbidden functions, no positional parameters (`?`), and no parameters that
    name tables or columns (`IDENTIFIER(:name)`).
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read="spark") if s is not None]
    except ParseError as exc:
        raise QueryNotAllowedError(f"Could not parse the query: {_first_line(exc)}") from None
    if len(statements) != 1:
        raise QueryNotAllowedError("Send exactly one statement")
    (statement,) = statements
    if not isinstance(statement, exp.Query):
        raise QueryNotAllowedError(
            "Only queries that read data can run here (SELECT, WITH ... SELECT)"
        )

    for function in statement.find_all(exp.Func):
        name = function.name if isinstance(function, exp.Anonymous) else function.sql_name()
        if name.lower() in FORBIDDEN_FUNCTIONS:
            raise QueryNotAllowedError(f"The function {name.lower()} is not allowed")

    known = {catalog.lower() for catalog in catalogs}
    ctes = {cte.alias_or_name.lower() for cte in statement.find_all(exp.CTE)}
    for table in statement.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier | exp.Dot):
            raise QueryNotAllowedError(f"Table functions are not allowed: {table.this.sql()}")
        parts = [part.name for part in table.parts]
        if len(parts) == 1 and parts[0].lower() in ctes:
            continue
        if len(parts) == 2 and parts[0].lower() in FILE_FORMATS:
            _check_files(parts[1], known)
            continue
        if len(parts) < 3 or parts[0].lower() not in known:
            raise QueryNotAllowedError(
                f"Name tables in full, as catalog.namespace.table, with a catalog of "
                f"this project: {'.'.join(parts)}"
            )

    names: set[str] = set()
    for placeholder in statement.find_all(exp.Placeholder):
        if not placeholder.name or placeholder.name == "?":
            raise QueryNotAllowedError("Name each parameter, as in :customer_id; ? is not allowed")
        if any(
            isinstance(node, exp.Anonymous) and node.name.lower() == "identifier"
            for node in _ancestors(placeholder)
        ):
            raise QueryNotAllowedError(
                f"A parameter cannot name a table or a column: IDENTIFIER(:{placeholder.name})"
            )
        names.add(placeholder.name)
    return names


def read_by(sql: str) -> list[tuple[str, ...] | VolumePath]:
    """What a checked query names, each once: the parts of its tables' and views' full names,
    and the volume paths. Not what a view reads: only the catalog server knows. Nothing for a
    query that no longer parses."""
    try:
        statement = sqlglot.parse_one(sql, read="spark")
    except ParseError:
        return []
    found: dict[tuple[str, ...] | VolumePath, None] = {}
    for table in statement.find_all(exp.Table):
        parts = tuple(part.name for part in table.parts)
        if len(parts) == 2 and parts[0].lower() in FILE_FORMATS:
            found[VolumePath.parse(parts[1])] = None
        elif len(parts) >= 3:  # any other is a CTE
            found[parts] = None
    return list(found)


def may_select_from(parts: tuple[str, ...]) -> bool:
    """Whether a table's full name may be that of another table and what to read of it, as in
    lab.ops.orders.snapshots. It is a table of its own when namespace ops.orders has one."""
    last = parts[-1].lower()
    return len(parts) > 3 and (last in TABLE_SELECTORS or last.startswith(TABLE_SELECTOR_PREFIXES))


async def _active_catalogs(session: AsyncSession, project_id: uuid.UUID) -> list[QueryCatalog]:
    catalogs = await session.scalars(
        select(Catalog)
        .where(Catalog.project_id == project_id, Catalog.status == CatalogStatus.ACTIVE)
        .order_by(Catalog.sql_name)
    )
    return [QueryCatalog(c.sql_name, c.project_id, c.id) for c in catalogs]


async def check_project_query(session: AsyncSession, project_id: uuid.UUID, sql: str) -> set[str]:
    """Check `sql` against the project's active catalogs and return its named parameters."""
    catalogs = await _active_catalogs(session, project_id)
    return check_query(sql, [c.name for c in catalogs])


async def run_project_query(
    session: AsyncSession,
    engine: QueryEngine,
    subject: ProjectSubject,
    sql: str,
    max_rows: int,
    args: Mapping[str, QueryArg] | None = None,
) -> QueryResult:
    """Check `sql` against the active catalogs of `subject`'s project and run it on
    `engine`, as `subject`: the catalog server refuses what its grants do not give. Raises
    LossWaitsError while it does not have a change that takes access from `subject`."""
    catalogs = await _active_catalogs(session, subject.project_id)
    check_query(sql, [c.name for c in catalogs])
    if await loss_waits(session, subject):
        raise LossWaitsError
    try:
        return await engine.run(subject, catalogs, sql, max_rows, args)
    except UnknownCatalogError as exc:
        if table := _table_of(sql, exc.catalog):
            raise TableNotFoundError(table) from None
        raise  # a view that the query reads is on that catalog


def _table_of(sql: str, catalog: str) -> str | None:
    """The first table that `sql` names in `catalog`, as it is written there."""
    for table in sqlglot.parse_one(sql, read="spark").find_all(exp.Table):
        parts = [part.name for part in table.parts]
        if len(parts) >= 3 and parts[0].lower() == catalog.lower():
            return ".".join(parts)
    return None


class QueryService:
    """Runs SQL as the caller (`principal`), on the active catalogs of one project.

    The catalog server refuses what the caller may not read (grants/). Only queries that
    read run here; see check_query.
    """

    def __init__(
        self,
        session: AsyncSession,
        engine: QueryEngine,
        principal: Principal,
    ) -> None:
        self.session = session
        self.engine = engine
        self.principal = principal

    async def run(self, project_id: str, sql: str, max_rows: int) -> QueryResult:
        project = await find_project(self.session, self.principal, project_id)
        subject = reader(self.principal, project.id)
        return await run_project_query(self.session, self.engine, subject, sql, max_rows)


def _check_files(path: str, catalogs: Collection[str]) -> None:
    """Spark reads files by path only in the volumes of `catalogs`."""
    if not path.startswith(SCHEME):
        raise QueryNotAllowedError(f"Files are read from volumes only, as {SCHEME}…: {path}")
    try:
        catalog = VolumePath.parse(path).catalog
    except InvalidPathError as exc:
        raise QueryNotAllowedError(f"{exc}: {path}") from None
    if catalog.lower() not in catalogs:
        raise QueryNotAllowedError(f"The catalog {catalog} is not one of this project: {path}")


def _ancestors(node: exp.Expr) -> Iterator[exp.Expr]:
    while node.parent is not None:
        node = node.parent
        yield node


def _first_line(error: ParseError) -> str:
    # sqlglot's message continues with the query, underlined with terminal escapes.
    return str(error).splitlines()[0]
