from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from control_plane.access import UsableAccounts
from control_plane.ids import ShortId
from control_plane.ingestions.schemas import Identifier
from control_plane.scripts.code import GivenCode, ScriptCode
from control_plane.scripts.models import Script
from control_plane.targets.schemas import (
    CODE_SECRET,
    HAS_CODE_SECRET,
    RUN_AS,
    RUN_AS_ID,
    CatalogName,
    CodeSecret,
)
from control_plane.users.schemas import RunAsRead


class ScriptCreate(BaseModel):
    """A Python file or notebook for a job to run."""

    model_config = ConfigDict(extra="forbid")

    code: GivenCode = Field(
        description="The file, and where it is: a folder of a workspace, which is published, or "
        "a Git repository. Every run gets all the files there"
    )
    code_secret: CodeSecret | None = Field(default=None, description=CODE_SECRET)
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
    """Only what is given changes. Runs keep the published code until the next publish; the rest,
    and code from Git, counts for the runs that start from now on. Code settings that may not
    keep the saved secret (another Git server) remove it, unless code_secret gives a new one."""

    model_config = ConfigDict(extra="forbid")

    code: GivenCode | None = Field(
        default=None,
        description="Another file, folder, workspace, repository or branch. Its `kind` stays as "
        "the job was made with",
    )
    code_secret: CodeSecret | None = Field(default=None, description="Empty to remove it")
    run_as_id: ShortId | None = Field(default=None, description=RUN_AS_ID)
    catalog: CatalogName | None = Field(
        default=None,
        description="Name in SQL of the default catalog. Null for it and for `namespace` takes "
        "the default away",
    )
    namespace: Identifier | None = Field(default=None, description="The default namespace")


class ScriptRead(BaseModel):
    """The Python file or notebook a job runs."""

    code: ScriptCode
    code_location: str = Field(description="Where the file is, as people write it")
    has_code_secret: bool = Field(description=HAS_CODE_SECRET)
    catalog: str | None = Field(description="Where tables named without a catalog are, if set")
    namespace: str | None = Field(description="Where tables named without a namespace are, if set")
    run_as: RunAsRead = Field(description=RUN_AS)
    use_permission: bool = Field(
        description="Whether you have use permission on its run-as account: to publish its code, "
        "to start runs with other values, and to see the values, logs and outputs of its runs"
    )
    published_version: int | None = Field(
        description="The latest version, which runs run. Null for code from Git"
    )

    @classmethod
    def of(cls, script: Script, usable: UsableAccounts) -> Self:
        return cls(
            code=script.code_source(),
            code_location=script.code_location,
            has_code_secret=script.sealed_code_secret is not None,
            catalog=script.catalog.sql_name if script.catalog else None,
            namespace=script.namespace,
            run_as=RunAsRead.model_validate(script.run_as),
            use_permission=script.run_as_id in usable,
            published_version=script.published_version,
        )
