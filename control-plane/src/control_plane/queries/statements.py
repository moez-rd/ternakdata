"""Which SQL a caller may run: one read-only query, on the project's own catalogs.

Checked before the engine sees the query, because the engine session holds the
control plane's own catalog credential: a statement that changes the session (SET),
writes data, or reaches outside the project's catalogs must never get there.
Parsed with sqlglot, in Spark's dialect.
"""

from collections.abc import Collection

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from control_plane.errors import InvalidRequestError

# Spark functions that call Java methods on the engine's server.
FORBIDDEN_FUNCTIONS = frozenset({"reflect", "java_method", "try_reflect"})


class QueryNotAllowedError(InvalidRequestError):
    pass


def check_query(sql: str, catalogs: Collection[str]) -> None:
    """Raises QueryNotAllowedError unless `sql` is one query that reads only `catalogs`."""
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
        if len(parts) < 3 or parts[0].lower() not in known:
            raise QueryNotAllowedError(
                f"Name tables in full, as catalog.namespace.table, with a catalog of "
                f"this project: {'.'.join(parts)}"
            )


def _first_line(error: ParseError) -> str:
    # sqlglot's message continues with the query, underlined with terminal escapes.
    return str(error).splitlines()[0]
