"""What Spark's messages leave out about access."""

import re

# Lakekeeper answers the same for what is not there and what the run's account may not see, so
# Spark only says that it is not there.
NOT_FOUND = re.compile(
    r"(\[TABLE_OR_VIEW_NOT_FOUND\] The table or view \S+) cannot be found"
    r"|(NoSuchWarehouseException\) A warehouse '[^']+') does not exist"
)
# What Lakekeeper refuses: "Table action `can_write_data` forbidden on table 'raw.orders' in
# warehouse `<catalog id>`".
FORBIDDEN = re.compile(
    r"Forbidden: \w+ action `can_(\w+)` forbidden on ((?:.+? in )?warehouse `[^`]+`)"
)
READS = ("read", "get", "list", "include", "use")


def reason(error: object) -> str:
    """Why the code failed, on one line: the error's first line, saying of a missing table or
    catalog that access may be what is missing, and of a refused one which access is.

    When a Spark task is refused, only a later line says so: then it is that one."""
    message = str(error).strip()
    first = message.splitlines()[0] if message else ""
    refused = FORBIDDEN.search(message)
    if refused is not None and FORBIDDEN.search(first) is None:
        first = refused[0]
    return NOT_FOUND.sub(_not_found, FORBIDDEN.sub(_no_access, first))


def _not_found(found: re.Match[str]) -> str:
    return f"{found[1] or found[2]} not found, or the run's service account has no access"


def _no_access(found: re.Match[str]) -> str:
    access = "read" if found[1].startswith(READS) else "write"
    return f"The run's service account has no {access} access to {found[2]}"
