"""Where a script's file is: in a shared workspace, or in a Git repository."""

from typing import TYPE_CHECKING, Annotated

from pydantic import AfterValidator, Field, TypeAdapter

from control_plane.code_sources.git import GitSettings
from control_plane.code_sources.workspace import FilePath, WorkspaceSettings


class GitFile(GitSettings):
    """A file of a Git repository."""

    main: FilePath = Field(
        title="Main file",
        description="The file to run, as a path in the repository: a Python file (.py) or a "
        "notebook (.ipynb)",
    )

    def location(self, workspace: str | None) -> str:
        return f"{super().location(workspace)}: {self.main}"


def _check_main(code: ScriptCode) -> ScriptCode:
    if not code.main.endswith((".py", ".ipynb")):
        raise ValueError("The main file must be a Python file (.py) or a notebook (.ipynb)")
    return code


if TYPE_CHECKING:
    ScriptCode = GitFile | WorkspaceSettings
else:
    ScriptCode = Annotated[GitFile | WorkspaceSettings, Field(discriminator="kind")]

# As a request gives it.
GivenCode = Annotated[ScriptCode, AfterValidator(_check_main)]

SCRIPT_CODE: TypeAdapter[ScriptCode] = TypeAdapter(ScriptCode)
