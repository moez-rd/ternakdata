"""Paths in volumes, checked in this one place.

A file has a logical path, the same in the API, Spark and Python:

    volume://<catalog>/<namespace>/<volume>/<path>

Its bytes live in the catalog's bucket under `volumes/<volume id>/<path>`, a key that
only `object_key` builds, from a checked path. A client never gives a key, and nothing
it sends can climb out of its volume: volumes share the bucket with the catalog's tables.
"""

import re
import uuid
from dataclasses import dataclass
from urllib.parse import unquote

from control_plane.errors import InvalidRequestError

SCHEME = "volume://"
# Every volume's files sit under it, apart from Lakekeeper's table locations.
VOLUMES_PREFIX = "volumes/"
# S3 keys hold at most 1024 bytes; the rest is for `volumes/<uuid>/`.
MAX_PATH_BYTES = 900
# Control characters, C0 and C1 and DEL.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
# Catalog slugs, namespaces and volume names are plain identifiers.
NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class InvalidVolumePathError(InvalidRequestError):
    """A path that is malformed or would leave its volume."""


def check_file(path: str) -> str:
    """A file's path, relative to its volume: `a/b.csv`. Returned as it is."""
    if path.endswith("/"):
        raise InvalidVolumePathError(f"'{path}' is a folder, not a file")
    _check_segments(path)
    return path


def check_folder(path: str) -> str:
    """A folder's path, relative to its volume, returned with one trailing slash:
    `a/b` and `a/b/` give `a/b/`; "" and "/" give "", the volume itself."""
    if path in ("", "/"):
        return ""
    folder = path.removesuffix("/")
    _check_segments(folder)
    return folder + "/"


def object_key(volume_id: uuid.UUID, path: str) -> str:
    """The bucket key of a checked file or folder path. The only place keys are built."""
    return f"{VOLUMES_PREFIX}{volume_id}/{path}"


def volume_prefix(volume_id: uuid.UUID) -> str:
    return object_key(volume_id, "")


@dataclass(frozen=True)
class VolumePath:
    catalog: str
    namespace: str
    volume: str
    # Relative to the volume: a file, a folder ending with "/", or "" for the volume.
    path: str

    def __str__(self) -> str:
        return f"{SCHEME}{self.catalog}/{self.namespace}/{self.volume}/{self.path}"

    @classmethod
    def parse(cls, text: str) -> VolumePath:
        if not text.startswith(SCHEME):
            raise InvalidVolumePathError(f"A volume path starts with {SCHEME}")
        parts = text.removeprefix(SCHEME).split("/", 3)
        if len(parts) < 3 or not all(NAME.match(name) for name in parts[:3]):
            raise InvalidVolumePathError(
                f"A volume path is {SCHEME}<catalog>/<namespace>/<volume>/<path>"
            )
        rest = parts[3] if len(parts) == 4 else ""
        path = check_folder(rest) if rest == "" or rest.endswith("/") else check_file(rest)
        return cls(parts[0], parts[1], parts[2], path)


def logical_path(catalog: str, namespace: str, volume: str, path: str) -> str:
    return str(VolumePath(catalog, namespace, volume, path))


def _check_segments(path: str) -> None:
    if len(path.encode()) > MAX_PATH_BYTES:
        raise InvalidVolumePathError(f"A path holds at most {MAX_PATH_BYTES} bytes")
    # Decoded as far as it goes too: anything that decodes the path later, a URL or a
    # Hadoop path, must not find `..` in it either.
    forms = [path]
    while (decoded := unquote(forms[-1])) != forms[-1]:
        forms.append(decoded)
    for form in forms:
        if form.startswith("/"):
            raise InvalidVolumePathError("A path is relative to its volume: no leading '/'")
        if "\\" in form:
            raise InvalidVolumePathError("A path separates folders with '/', not '\\'")
        if CONTROL.search(form):
            raise InvalidVolumePathError("A path cannot hold control characters")
        for segment in form.split("/"):
            if segment in ("", ".", ".."):
                raise InvalidVolumePathError(
                    f"'{path}' has an empty, '.' or '..' part; none is allowed"
                )
