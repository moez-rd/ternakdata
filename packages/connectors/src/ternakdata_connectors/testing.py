"""What the contract tests need from a connector's example source."""

from dataclasses import dataclass
from pathlib import Path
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
    # A source as the API takes it. Its first item is a plain one (no parent) named `item`.
    source: dict[str, Any]
    # The first item's name: a table that holds rows, or files that are there.
    item: str
    # What list_objects finds, when it is not `item`: for files, the first item's folder (a/b/).
    listed: str | None = None
    options: Options = Options()


def example_file(kind: str, name: str) -> str:
    """The text of config `name` in `examples/source-<kind>/compose.yaml`.

    Example files live inline in the compose file (`configs.<name>.content`), so the
    overlay needs no other file. `$$` is compose's escape for `$`.
    """
    compose = Path(__file__).parents[4] / "examples" / f"source-{kind}" / "compose.yaml"
    lines = compose.read_text(encoding="utf-8").splitlines()
    start = lines.index(f"  {name}:") + 2  # past `content: |`
    body: list[str] = []
    for line in lines[start:]:
        if line and not line.startswith("      "):
            break
        body.append(line[6:])
    return "\n".join(body).rstrip().replace("$$", "$") + "\n"
