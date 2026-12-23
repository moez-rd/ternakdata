"""Making and changing a job's script. JobService saves it with the job, and starts its runs."""

from collections.abc import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import InvalidRequestError
from control_plane.ids import new_id
from control_plane.jobs.models import Job
from control_plane.projects.models import Project
from control_plane.scripts.models import Script
from control_plane.scripts.parameters import Value, with_values
from control_plane.scripts.schemas import ScriptCreate, ScriptUpdate
from control_plane.sealing import SecretBox
from control_plane.service_accounts.run_as import find_run_as
from control_plane.targets.code import set_code, set_code_secret
from control_plane.targets.execution import find_active_catalog
from control_plane.targets.models import RunParameters, Target


async def new_script(
    session: AsyncSession,
    secret_box: SecretBox,
    project: Project,
    display_name: str,
    data: ScriptCreate,
) -> Script:
    """The script of a new job named `display_name`, not saved. The job takes its id."""
    script = Script(
        # Known before the insert: the secret is sealed for this row.
        id=await new_id(session, Job, Target),
        project_id=project.id,
        display_name=display_name,
        catalog=None
        if data.catalog is None
        else await find_active_catalog(session, project, data.catalog),
        namespace=data.namespace,
        run_as=await find_run_as(session, project, data.run_as_id),
    )
    await set_code(session, project, script, data.code)
    if data.code_secret is not None:
        set_code_secret(script, secret_box, data.code_secret)
    return script


async def change_script(
    session: AsyncSession,
    secret_box: SecretBox,
    project: Project,
    script: Script,
    data: ScriptUpdate,
) -> None:
    """Changes what is given, and saves nothing."""
    if data.code is not None:
        kind = script.code["kind"]
        if data.code.kind != kind:
            # The script would be left without published code, or with versions it never runs.
            raise InvalidRequestError(
                f"Where the code of {script.label} comes from is fixed: make another job to move "
                f"from {kind} to {data.code.kind}"
            )
        await set_code(session, project, script, data.code)
    if data.code_secret is not None:
        set_code_secret(script, secret_box, data.code_secret)
    given = data.model_fields_set
    if given & {"catalog", "namespace"}:
        namespace = data.namespace if "namespace" in given else script.namespace
        catalog = script.catalog
        if "catalog" in given:
            catalog = (
                None
                if data.catalog is None
                else await find_active_catalog(session, project, data.catalog)
            )
        if (catalog is None) != (namespace is None):
            raise InvalidRequestError("A default catalog and a default namespace go together")
        script.catalog = catalog
        script.namespace = namespace
    if data.run_as_id is not None:
        script.run_as = await find_run_as(session, project, data.run_as_id)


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
