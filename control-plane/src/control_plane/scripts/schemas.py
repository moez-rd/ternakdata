from typing import Annotated, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from control_plane.access import UsableAccounts
from control_plane.code_sources.base import CodeSourceSettings
from control_plane.code_sources.registry import Code
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.ids import ShortId
from control_plane.ingestions.schemas import Identifier
from control_plane.scripts.models import Script
from control_plane.targets.schemas import RUN_AS, RUN_AS_ID, CatalogName
from control_plane.users.schemas import RunAsRead


def _check_main[T: CodeSourceSettings](code: T) -> T:
    if isinstance(code, WorkspaceSettings) and not code.main.endswith((".py", ".ipynb")):
        raise ValueError("The main file must be a Python file (.py) or a notebook (.ipynb)")
    return code


class ScriptCreate(BaseModel):
    """A Python file or notebook for a job to run."""

    model_config = ConfigDict(extra="forbid")

    code: Annotated[WorkspaceSettings, AfterValidator(_check_main)] = Field(
        description="The file, and the folder to publish: every run gets the files in it"
    )
    run_as_id: ShortId = Field(description=RUN_AS_ID)
    catalog: CatalogName | None = Field(
        default=None,
        description="Name in SQL of the catalog that tables named without one are in. Together "
        "with `namespace`, or neither: then the code names its tables in full",
    )
    namespace: Identifier | None = Field(
        default=None, description="The namespace that tables named without one are in"
    )

    @model_validator(mode="after")
    def _check_default(self) -> Self:
        if (self.catalog is None) != (self.namespace is None):
            raise ValueError("A default catalog and a default namespace go together")
        return self


class ScriptUpdate(BaseModel):
    """Only what is given changes. Runs keep the published code until the next publish; the rest
    counts for the runs that start from now on."""

    model_config = ConfigDict(extra="forbid")

    code: Annotated[Code, AfterValidator(_check_main)] | None = Field(
        default=None,
        description="Another file, folder or workspace. Its `kind` stays as the job was made with",
    )
    run_as_id: ShortId | None = Field(default=None, description=RUN_AS_ID)
    catalog: CatalogName | None = Field(
        default=None,
        description="Name in SQL of the default catalog. Null for it and for `namespace` takes "
        "the default away",
    )
    namespace: Identifier | None = Field(default=None, description="The default namespace")


class ScriptRead(BaseModel):
    """The Python file or notebook a job runs."""

    code: WorkspaceSettings
    code_location: str = Field(description="Where the file is, as people write it")
    catalog: str | None = Field(description="Where tables named without a catalog are, if set")
    namespace: str | None = Field(description="Where tables named without a namespace are, if set")
    run_as: RunAsRead = Field(description=RUN_AS)
    use_permission: bool = Field(
        description="Whether you have use permission on its run-as account: to publish its code, "
        "to start runs with other values, and to see the values, logs and outputs of its runs"
    )
    published_version: int | None = Field(description="The latest version, which runs run")

    @classmethod
    def of(cls, script: Script, usable: UsableAccounts) -> Self:
        code = script.workspace_code()
        return cls(
            code=code,
            code_location=code.location(
                script.workspace.display_name if script.workspace else None
            ),
            catalog=script.catalog.sql_name if script.catalog else None,
            namespace=script.namespace,
            run_as=RunAsRead.model_validate(script.run_as),
            use_permission=script.run_as_id in usable,
            published_version=script.published_version,
        )
