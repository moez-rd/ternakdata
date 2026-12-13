"""Writes the REST API's OpenAPI schema to a file, for the docs site's API reference.

Run with `bun run docs:openapi`; a test fails when the file is out of date.
"""

import json
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any

from control_plane.auth.authenticator import Authenticator
from control_plane.main import create_app


def schema() -> dict[str, Any]:
    """The schema as the running control plane serves it at `/openapi.json`."""
    return create_app(Authenticator(None, timedelta(hours=1))).openapi()


def render() -> str:
    return json.dumps(schema(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(render(), encoding="utf-8", newline="\n")
