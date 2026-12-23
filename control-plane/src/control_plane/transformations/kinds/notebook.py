"""Notebook: an .ipynb file, run by the Python runner (runners/python) as a Python file is,
cell by cell on an IPython kernel, with the run's parameters in a cell after the one
tagged `parameters`. The executed notebook is kept as the run's output (runs/outputs.py).
"""

from typing import Annotated

from pydantic import AfterValidator, Field

from control_plane.transformations.kinds.base import TransformationKind
from control_plane.transformations.kinds.python import (
    PythonRunRequest,
    PythonSettings,
    check_request,
    main_file,
    spec,
)


class NotebookSettings(PythonSettings):
    """A Python transformation's settings, with a notebook as its main file."""

    main: Annotated[
        str, Field(max_length=1024), AfterValidator(main_file(".ipynb", "a notebook (.ipynb)"))
    ] = Field(
        default="main.ipynb",
        title="Main file",
        description="The notebook a run runs, as a path in the code",
    )


def check_main(settings: NotebookSettings, main: str) -> str | None:
    if main != settings.main:
        return f"The main file of this notebook transformation is {settings.main}"
    return None


NOTEBOOK = TransformationKind(
    kind="notebook",
    title="Notebook",
    runner="python",
    settings=NotebookSettings,
    run_request=PythonRunRequest,
    spec=spec,
    check_main=check_main,
    check_request=check_request,
    main=lambda settings: settings.main,
)
