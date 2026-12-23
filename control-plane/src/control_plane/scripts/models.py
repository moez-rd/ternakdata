import uuid

from sqlalchemy import ForeignKeyConstraint
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.code_sources.registry import code_settings
from control_plane.scripts.code import SCRIPT_CODE, ScriptCode
from control_plane.targets.models import CodeTarget, TargetKind


class Script(CodeTarget):
    """The Python file or notebook that one job runs: made with the job, and with its id and
    name. The job keeps the parameters.

    A run gets the published code, or the latest commit of code from Git, with a Spark of its
    own that has every active catalog of the project. `catalog` and `namespace` are where a
    table named without them is, if set.
    """

    __tablename__ = "scripts"
    __table_args__ = (
        ForeignKeyConstraint(
            ["id", "project_id"],
            ["targets.id", "targets.project_id"],
            ondelete="CASCADE",
        ),
    )
    __mapper_args__ = {
        "polymorphic_identity": TargetKind.SCRIPT,
        "polymorphic_load": "selectin",
        "eager_defaults": True,
    }

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    project_id: Mapped[uuid.UUID] = mapped_column()

    @property
    def noun(self) -> str:
        """People see the job only."""
        return "job"

    def code_source(self) -> ScriptCode:
        """Its main file says whether it is a notebook."""
        return code_settings(SCRIPT_CODE, self.code, self.workspace.id if self.workspace else None)
