"""A folder of the project's shared workspace. Runs run the version an owner published
last (transformations.versions), never the live files."""

from typing import Annotated, Any, ClassVar, Literal

from pydantic import AfterValidator, Field

from control_plane import paths
from control_plane.transformations.code_sources.base import (
    CodeSource,
    CodeSourceSettings,
    PublishedCode,
)
from control_plane.workspaces.service import MAX_PATH_BYTES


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


class WorkspaceSettings(CodeSourceSettings):
    kind: Literal["workspace"]
    folder: Annotated[str, AfterValidator(_folder)] = Field(
        title="Folder",
        description="A folder of the project's shared workspace, such as dbt/shop; empty "
        "for its top. Runs get every file in it",
    )
    main: Annotated[str, AfterValidator(_file)] = Field(
        title="Main file",
        description="The file the transformation runs, in the folder, as its kind asks: "
        "dbt_project.yml for dbt",
    )

    published: ClassVar[bool] = True

    @property
    def main_path(self) -> str:
        """The main file's path in the workspace."""
        return f"{self.folder}/{self.main}" if self.folder else self.main

    def location(self) -> str:
        return f"Shared/{self.main_path}"

    def keeps_secret(self, old: CodeSourceSettings) -> bool:
        return False

    def runner_spec(self, secret: str | None, published: PublishedCode | None) -> dict[str, Any]:
        assert published is not None, "a run of workspace code runs a published version"
        return {"kind": "workspace", "version": published.version, "files": published.files}


WORKSPACE = CodeSource(kind="workspace", title="Workspace", settings=WorkspaceSettings, secret=None)
