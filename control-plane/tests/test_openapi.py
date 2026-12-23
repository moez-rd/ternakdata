import json
from pathlib import Path

from control_plane.openapi import schema

SNAPSHOT = Path(__file__).parents[2] / "website" / "public" / "openapi.json"


def test_the_docs_snapshot_matches_the_api() -> None:
    written = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert written == schema(), "The API changed: run `bun run docs:openapi` and commit the file."
