"""Making a job's script. JobService saves it with the job, and starts its runs."""

from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.code_sources.registry import stored_code
from control_plane.errors import InvalidRequestError
from control_plane.ids import new_id
from control_plane.jobs.models import Job
from control_plane.projects.models import Project
from control_plane.scripts.models import Script
from control_plane.scripts.parameters import Value, with_values
from control_plane.scripts.schemas import ScriptCreate
from control_plane.service_accounts.run_as import find_run_as
from control_plane.targets.execution import find_active_catalog
from control_plane.targets.models import RunParameters, Target
from control_plane.workspaces.service import find_code_workspace


async def new_script(
    session: AsyncSession, project: Project, display_name: str, data: ScriptCreate
) -> Script:
    """The script of a new job named `display_name`, not saved. The job takes its id."""
    return Script(
        id=await new_id(session, Job, Target),
        project_id=project.id,
        display_name=display_name,
        code=stored_code(data.code),
        workspace=await find_code_workspace(session, project, data.code.workspace_id),
        catalog=None
        if data.catalog is None
        else await find_active_catalog(session, project, data.catalog),
        namespace=data.namespace,
        run_as=await find_run_as(session, project, data.run_as_id),
    )


def other_values(job: Job, values: Mapping[str, Value]) -> RunParameters:
    """The parameters of a run of the job with these values for some of its script's."""
    if not isinstance(job.parameters, list):
        raise InvalidRequestError(
            f"Job '{job.display_name}' runs {job.target.label} as it is set: only a job with a "
            "script takes other values for a run"
        )
    try:
        return with_values(job.parameters, values)
    except ValueError as error:
        raise InvalidRequestError(f"Not valid parameters for {job.target.label}: {error}") from None
