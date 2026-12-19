"""Types that more than one connector uses."""

import re
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, Field

# A plain SQL identifier, as dlt and Iceberg keep it: for schemas, tables and columns.
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$", max_length=63)]

Mode = Literal["replace", "append", "merge"]
MODE_DESCRIPTION = (
    "replace: copy it all each run. append: add rows; with a cursor, only rows past the last "
    "run's cursor. merge: upsert rows by primary key"
)


CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def _folder(path: str) -> str:
    """A folder: "" for the whole place, else parts without `.`, `..`, empty ones,
    backslashes or control characters. Kept without a trailing slash."""
    folder = path.strip("/")
    if not folder:
        return ""
    if "\\" in folder or CONTROL.search(folder):
        raise ValueError("a folder holds no backslash or control character")
    if any(part in ("", ".", "..") for part in folder.split("/")):
        raise ValueError("a folder has no empty, '.' or '..' part")
    return folder


def _glob(pattern: str) -> str:
    if pattern.startswith("/") or "\\" in pattern or CONTROL.search(pattern):
        raise ValueError("a glob is relative to its folder, with '/' between folders")
    if any(part in (".", "..") for part in pattern.split("/")):
        raise ValueError("a glob has no '.' or '..' part")
    return pattern


# A folder of a bucket or a volume, and a glob of files below one.
Folder = Annotated[str, Field(max_length=900), AfterValidator(_folder)]
Glob = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_glob)]
GLOB_DESCRIPTION = (
    "Which files below {below}: * within one folder, ** across folders, such as **/*.csv"
)


def matches(glob: str, relative_path: str) -> bool:
    """Whether the file at `relative_path`, below a folder, is one `glob` picks."""
    return PurePosixPath(relative_path).full_match(glob)


def write_disposition(mode: Mode) -> Any:
    """A mode as dlt's write_disposition takes it."""
    if mode == "merge":
        return {"disposition": "merge", "strategy": "upsert"}
    return mode


def unique(names: list[str], noun: str) -> None:
    if len(names) != len(set(names)):
        raise ValueError(f"each {noun} may be listed once")
