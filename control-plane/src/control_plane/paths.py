"""Relative paths of files in a container, a volume or a workspace, checked in one way.

Nothing a client sends may climb out of its container: no `..`, `.`, empty parts,
backslashes, control characters or leading `/`, also once percent-decoded.
"""

import re
from urllib.parse import unquote

from control_plane.errors import InvalidRequestError

# Control characters, C0 and C1 and DEL.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class InvalidPathError(InvalidRequestError):
    """A path that is malformed or would leave its container."""


def check_segments(path: str, max_bytes: int) -> None:
    if len(path.encode()) > max_bytes:
        raise InvalidPathError(f"A path holds at most {max_bytes} bytes")
    # Decoded as far as it goes too: anything that decodes the path later, a URL or a
    # Hadoop path, must not find `..` in it either.
    forms = [path]
    while (decoded := unquote(forms[-1])) != forms[-1]:
        forms.append(decoded)
    for form in forms:
        if form.startswith("/"):
            raise InvalidPathError("A path is relative to its container: no leading '/'")
        if "\\" in form:
            raise InvalidPathError("A path separates folders with '/', not '\\'")
        if CONTROL.search(form):
            raise InvalidPathError("A path cannot hold control characters")
        for segment in form.split("/"):
            if segment in ("", ".", ".."):
                raise InvalidPathError(f"'{path}' has an empty, '.' or '..' part; none is allowed")


def check_file(path: str, max_bytes: int) -> str:
    """A file's path: `a/b.csv`. Returned as it is."""
    if path.endswith("/"):
        raise InvalidPathError(f"'{path}' is a folder, not a file")
    check_segments(path, max_bytes)
    return path


def check_folder(path: str, max_bytes: int) -> str:
    """A folder's path, returned with one trailing slash: `a/b` and `a/b/` give `a/b/`;
    "" and "/" give "", the container itself."""
    if path in ("", "/"):
        return ""
    folder = path.removesuffix("/")
    check_segments(folder, max_bytes)
    return folder + "/"
