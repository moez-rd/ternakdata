"""What a Python ingestion reads: the dlt source its own code gives, from a .py file of a
published version of the project's shared workspace. Not a connector: it may use a
connection of any kind, whose settings and secret the code gets, or none."""

from typing import Annotated, ClassVar

from pydantic import AfterValidator, Field

from ternakdata_connectors.base import Source
from ternakdata_connectors.types import Folder, Identifier, _folder

# The kind of an ingestion's source that runs code, beside the connectors' kinds and volume.
KIND = "python"
TITLE = "Python"


def _main(path: str) -> str:
    if not path.endswith(".py"):
        raise ValueError("the main file is a .py file")
    checked = _folder(path)
    if checked != path:
        raise ValueError("the main file is relative to the folder, without a leading '/'")
    return path


MainFile = Annotated[str, Field(min_length=4, max_length=900), AfterValidator(_main)]


class PythonSource(Source):
    """A function of a .py file that gives a dlt source, or resources. A run calls it with
    `settings` and `secret`, those of them it takes, and loads every resource it gives,
    each into the table dlt names it by."""

    # No items: the code gives its resources, which a run finds out.
    items_field: ClassVar[str] = ""

    folder: Folder = Field(
        default="", description="The folder of the project's shared workspace. Empty: its top"
    )
    main: MainFile = Field(default="main.py", description="The .py file, relative to the folder")
    function: Identifier = Field(
        default="source", description="The function in it that gives the dlt source"
    )

    @property
    def table_names(self) -> list[str]:
        """None known before a run: it loads every resource the code gives."""
        return []
