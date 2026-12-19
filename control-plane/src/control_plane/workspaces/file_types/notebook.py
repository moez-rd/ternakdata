"""Jupyter notebooks, nbformat 4. Saved without their outputs: those belong to runs.

Empty content is a new notebook with one empty code cell, so a file starts ready to edit.
"""

import json
import secrets
from typing import Any

import nbformat

from control_plane.workspaces.file_types.text import InvalidFileContentError, decode

# Cell ids, which nbformat 4.5 requires, came with this minor version.
IDS_MINOR = 5
# Of a validation error, shown to the caller; the rest may repeat a whole cell.
SHOWN_ERROR = 200


def normalize(content: bytes) -> bytes:
    if not content.strip():
        return _write(nbformat.v4.new_notebook(cells=[nbformat.v4.new_code_cell()]))
    try:
        data: Any = json.loads(decode(content))
    except ValueError:
        raise InvalidFileContentError("A notebook must be JSON") from None
    if not isinstance(data, dict) or data.get("nbformat") != 4:
        raise InvalidFileContentError("A notebook must be nbformat 4")
    cells = data.get("cells")
    if isinstance(cells, list):
        for cell in cells:
            if isinstance(cell, dict):
                _clean(cell)
    minor = data.get("nbformat_minor")
    data["nbformat_minor"] = max(minor, IDS_MINOR) if isinstance(minor, int) else IDS_MINOR
    notebook = nbformat.from_dict(data)
    try:
        nbformat.validate(notebook)
    except nbformat.ValidationError as exc:
        message = str(exc).splitlines()[0][:SHOWN_ERROR]
        raise InvalidFileContentError(f"Not a valid notebook: {message}") from None
    return _write(notebook)


def _write(notebook: nbformat.NotebookNode) -> bytes:
    return (nbformat.writes(notebook) + "\n").encode()


def _clean(cell: dict[str, Any]) -> None:
    if cell.get("cell_type") == "code":
        cell["outputs"] = []
        cell["execution_count"] = None
    # As Jupyter makes them, for notebooks written before ids.
    cell.setdefault("id", secrets.token_hex(4))
