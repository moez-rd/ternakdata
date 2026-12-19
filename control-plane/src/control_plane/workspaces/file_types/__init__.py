"""The file types a workspace may hold, keyed by extension.

A file's type follows its path and is never stored, so adding a type is one entry here.
The console picks an editor from a type's `editor`, never from the extension. A path
with any other extension is refused.
"""

import posixpath
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from control_plane.errors import InvalidRequestError
from control_plane.workspaces.file_types import notebook, text


class Editor(StrEnum):
    CODE = "code"
    NOTEBOOK = "notebook"
    MARKDOWN = "markdown"
    PLAIN = "plain"


@dataclass(frozen=True)
class FileType:
    extension: str
    media_type: str
    editor: Editor
    # For highlighting and, later, for running; None for prose.
    language: str | None
    # Checks content before it is saved and returns it as saved. Raises
    # InvalidFileContentError (from .text) when it cannot be saved.
    normalize: Callable[[bytes], bytes]


FILE_TYPES = {
    t.extension: t
    for t in (
        FileType(".sql", "application/sql", Editor.CODE, "sql", text.normalize),
        FileType(".py", "text/x-python", Editor.CODE, "python", text.normalize),
        FileType(
            ".ipynb", "application/x-ipynb+json", Editor.NOTEBOOK, "python", notebook.normalize
        ),
        FileType(".txt", "text/plain", Editor.PLAIN, None, text.normalize),
        # dbt projects: dbt_project.yml, sources and model properties.
        FileType(".yml", "application/yaml", Editor.CODE, "yaml", text.normalize),
    )
}


class UnknownFileTypeError(InvalidRequestError):
    """A path whose extension is not in FILE_TYPES."""


def file_type(path: str) -> FileType:
    """The type of a file, from its path's extension."""
    extension = posixpath.splitext(posixpath.basename(path))[1]
    found = FILE_TYPES.get(extension)
    if found is None:
        known = ", ".join(FILE_TYPES)
        raise UnknownFileTypeError(f"'{path}' is not a known file type. Known: {known}")
    return found
