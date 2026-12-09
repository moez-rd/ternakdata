"""Builds the runner's spec for a run the orchestrator claimed.

The orchestrator has no secrets of its own: it asks the control plane for each run's
spec (through internal/router.py), and the control plane decrypts what it needs here.
"""

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.connections.models import ConnectionKind
from control_plane.connections.service import api_login_of, login_of
from control_plane.errors import AppError, UnreadableSecretError
from control_plane.pipelines.models import Pipeline
from control_plane.pipelines.spec import pipeline_spec
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import Run
from control_plane.runs.schemas import PipelineRunRequest, TransformationRunRequest
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from control_plane.transformations.service import git_token_of
from control_plane.transformations.spec import transformation_spec

# Which runner a spec is for: the orchestrator picks the command by it.
Runner = Literal["ingest", "dbt"]


class RunCannotStart(Exception):
    """The run's target cannot be run as it is. The message is safe to show."""


async def build_spec(
    session: AsyncSession, run: Run, secret_box: SecretBox, environment: RunEnvironment
) -> tuple[Runner, dict[str, Any]]:
    """The runner for the run and its spec. The spec holds secrets: never log it.

    Raises RunCannotStart when the target cannot be run, saying why.
    """
    try:
        if run.pipeline_id is not None:
            pipeline = await session.get_one(Pipeline, run.pipeline_id)
            return "ingest", await _pipeline(pipeline, run, secret_box, environment)
        if run.transformation_id is not None:
            transformation = await session.get_one(Transformation, run.transformation_id)
            return "dbt", await _transformation(
                session, transformation, run, secret_box, environment
            )
    except UnreadableSecretError as exc:
        raise RunCannotStart(str(exc)) from None
    raise RunCannotStart("The run belongs to no pipeline or transformation")


async def _pipeline(
    pipeline: Pipeline, run: Run, secret_box: SecretBox, environment: RunEnvironment
) -> dict[str, Any]:
    _check_active(pipeline.catalog)
    connection = pipeline.connection
    if connection.kind == ConnectionKind.POSTGRES:
        login = login_of(connection, secret_box)
    else:
        login = api_login_of(connection, secret_box)
    auth = await _catalog_auth(environment)
    spec = pipeline_spec(pipeline, login, environment, auth)
    request = PipelineRunRequest.model_validate(run.parameters)
    spec["full_refresh"] = request.full_refresh
    spec["select"] = None
    if request.tables is not None:
        # The pipeline may have changed since the run was queued.
        spec["select"] = [name for name in pipeline.table_names if name in request.tables]
        if not spec["select"]:
            raise RunCannotStart("None of the tables asked for is in the pipeline any more")
    return spec


async def _transformation(
    session: AsyncSession,
    transformation: Transformation,
    run: Run,
    secret_box: SecretBox,
    environment: RunEnvironment,
) -> dict[str, Any]:
    _check_active(transformation.catalog)
    token = git_token_of(transformation, secret_box)
    # Every active catalog of the project: models may read sources from any of them.
    catalogs = await session.scalars(
        select(Catalog)
        .where(
            Catalog.project_id == transformation.project_id,
            Catalog.status == CatalogStatus.ACTIVE,
        )
        .order_by(Catalog.slug)
    )
    auth = await _catalog_auth(environment)
    spec = transformation_spec(transformation, catalogs.all(), token, environment, auth)
    # The dbt command and selection: the runner's spec has the same fields.
    return spec | TransformationRunRequest.model_validate(run.parameters).model_dump()


async def _catalog_auth(environment: RunEnvironment) -> dict[str, Any] | None:
    """The control plane's client credentials, for the runner (or Spark) to get its own
    tokens for the catalog server with. `environment.token_url` overrides the IdP's own."""
    oidc = environment.oidc
    if oidc is None:
        return None
    try:
        metadata = await oidc.metadata()
    except AppError as exc:
        raise RunCannotStart(str(exc)) from None
    return {
        "token_url": environment.token_url or metadata.token_endpoint,
        "client_id": oidc.config.client_id,
        "client_secret": oidc.config.client_secret,
        # Without a scope, Iceberg clients ask for their own ("catalog"), which IdPs such
        # as Keycloak refuse. openid is one every OpenID Connect IdP knows.
        "scope": environment.token_scope or "openid",
    }


def _check_active(catalog: Catalog) -> None:
    if catalog.status != CatalogStatus.ACTIVE:
        raise RunCannotStart(f"Catalog '{catalog.slug}' is not active")
