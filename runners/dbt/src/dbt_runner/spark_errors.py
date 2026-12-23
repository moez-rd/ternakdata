"""What Spark's messages leave out about access."""

import re

# Lakekeeper answers the same for what is not there and what the run's account may not see, so
# Spark only says that it is not there.
NOT_FOUND = re.compile(
    r"(\[TABLE_OR_VIEW_NOT_FOUND\] The table or view \S+) cannot be found"
    r"|(NoSuchWarehouseException\) A warehouse '[^']+') does not exist"
)


def with_access(message: str) -> str:
    """The message, saying of a missing table or catalog that access may be what is missing."""
    return NOT_FOUND.sub(
        lambda found: (
            f"{found[1] or found[2]} not found, or the run's service account has no access"
        ),
        message,
    )
