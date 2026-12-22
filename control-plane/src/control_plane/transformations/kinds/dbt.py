"""dbt: a dbt project, built on Spark by the dbt runner (runners/dbt)."""

import posixpath
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from control_plane.transformations.kinds.base import SpecParts, TransformationKind

# A dbt node selector: "fct_sales", "+fct_sales", "tag:nightly", "path:models/mart". One
# word, never starting with "-", which dbt would read as an option.
Selector = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9_.:/+*@,=][A-Za-z0-9_.:/+*@,=-]*$", max_length=200)
]


def _plain_path(value: str) -> str:
    parts = value.strip("/").split("/") if value.strip("/") else []
    if any(part in ("", ".", "..") or "\\" in part for part in parts):
        raise ValueError("must be a plain relative path, without . or .. parts")
    return "/".join(parts)


class DbtSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_dir: Annotated[str, Field(max_length=255), AfterValidator(_plain_path)] = Field(
        default="",
        title="Project folder",
        description="The folder of the code that holds dbt_project.yml; empty: its root",
    )


class DbtRunRequest(BaseModel):
    """What one run of a dbt transformation does: a dbt command, on all nodes or a
    selection."""

    model_config = ConfigDict(extra="forbid")

    command: Literal["build", "run", "test"] = "build"
    select: list[Selector] = Field(default=[], max_length=50, description="dbt --select")
    exclude: list[Selector] = Field(default=[], max_length=50, description="dbt --exclude")
    full_refresh: bool = Field(
        default=False, description="Rebuild incremental models from scratch (build and run)"
    )

    @model_validator(mode="after")
    def _check_full_refresh(self) -> Self:
        if self.full_refresh and self.command == "test":
            raise ValueError("full_refresh does not apply to the test command")
        return self


def spec(parts: SpecParts, settings: DbtSettings, request: DbtRunRequest) -> dict[str, Any]:
    """The dbt runner's RunSpec (runners/dbt/src/dbt_runner/spec.py)."""
    return {
        "transformation": parts.name,
        "code": parts.code,
        "auth": parts.auth,
        "project_dir": settings.project_dir,
        "spark": parts.spark,
        **request.model_dump(),
    }


def check_main(settings: DbtSettings, main: str) -> str | None:
    """dbt runs a project: its main file is the project's dbt_project.yml."""
    expected = posixpath.join(settings.project_dir, "dbt_project.yml")
    if main != expected:
        return f"The main file of a dbt transformation is its project's {expected}"
    return None


DBT = TransformationKind(
    kind="dbt",
    title="dbt",
    runner="dbt",
    settings=DbtSettings,
    run_request=DbtRunRequest,
    spec=spec,
    check_main=check_main,
)
