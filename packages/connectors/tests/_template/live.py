"""Template: starts the example in `examples/source-example/` for the contract tests.

Copy it to `tests/<kind>/live.py`. See `tests/postgres/live.py` (a database, loaded from the
example's SQL) and `tests/rest_api/live.py` (the example's own server, run in this process).
"""

from collections.abc import Generator
from contextlib import contextmanager

from ternakdata_connectors.testing import Live


@contextmanager
def start() -> Generator[Live]:
    """Start the example (or reach the one the tests run against), yield how to log in to it,
    and stop it again. Seed only what the example's own files hold."""
    yield Live(
        # A connection's settings, without the secret.
        settings={"host": "127.0.0.1", "port": 1234, "user": "reader"},
        secret="example-password",
        # One that the example refuses.
        wrong_secret="wrong-password",
        # A source whose first item is `item`: a table that holds rows.
        source={"tables": [{"name": "customers", "mode": "replace"}]},
        item="customers",
    )
