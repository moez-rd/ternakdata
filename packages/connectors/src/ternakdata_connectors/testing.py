"""What the contract tests need from a connector's example source."""

from dataclasses import dataclass
from typing import Any

from ternakdata_connectors.base import Options


@dataclass(frozen=True)
class Live:
    """A running example source (`examples/source-<kind>/`) and how to reach it.

    Every connector's `tests/<kind>/live.py` yields one from `start()`.
    """

    # A connection's settings as the API takes them, without the secret.
    settings: dict[str, Any]
    # The secret that signs in. None: the settings need none.
    secret: str | None
    # A secret the source refuses.
    wrong_secret: str
    # A source as the API takes it. Its first item is a plain one (no parent) that reads `table`.
    source: dict[str, Any]
    # The table that item copies. It holds rows.
    table: str
    options: Options = Options()
