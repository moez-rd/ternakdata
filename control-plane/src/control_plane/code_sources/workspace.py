"""A folder of a shared workspace of the project. Runs run the version published
last (versions.service), never the live files."""

from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, Field

from control_plane import paths
from control_plane.code_sources.base import (
    CodeSource,
    CodeSourceSettings,
    PublishedCode,
)
from control_plane.workspaces.limits import MAX_PATH_BYTES


def _folder(value: str) -> str:
    try:
        return paths.check_folder(value, MAX_PATH_BYTES).removesuffix("/")
    except paths.InvalidPathError as error:
        raise ValueError(str(error)) from None


def _file(value: str) -> str:
    try:
        return paths.check_file(value, MAX_PATH_BYTES)
    except paths.InvalidPathError as error:
        raise ValueError(str(error)) from None


# A file's path in the code.
FilePath = Annotated[str, AfterValidator(_file)]


class WorkspaceSettings(CodeSourceSettings):
    kind: Literal["workspace"]
    # Kept in targets.workspace_id, not with the other settings.
    workspace_id: str = Field(title="Workspace", description="A shared workspace of the project")
    folder: Annotated[str, AfterValidator(_folder)] = Field(
        default="",
        title="Folder",
        description="A folder of the workspace, such as dbt/shop; empty for its top. Runs "
        "get every file in it",
    )
    main: FilePath = Field(
        title="Main file",
        description="The file to run, as a path in the folder: dbt_project.yml for dbt, else a "
        "Python file (.py) or a notebook (.ipynb)",
    )

    published: ClassVar[bool] = True

    @property
    def main_path(self) -> str:
        """The main file's path in the workspace."""
        return f"{self.folder}/{self.main}" if self.folder else self.main

    def location(self, workspace: str | None) -> str:
        return f"{workspace}/{self.main_path}"

    def keeps_secret(self, old: CodeSourceSettings) -> bool:
        return False

    def runner_spec(self, secret: str | None, published: PublishedCode | None) -> dict[str, Any]:
        assert published is not None, "a run of workspace code runs a published version"
        return {"kind": "workspace", "version": published.version, "files": published.files}


WORKSPACE = CodeSource(kind="workspace", title="Workspace", settings=WorkspaceSettings, secret=None)
