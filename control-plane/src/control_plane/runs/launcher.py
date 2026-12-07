"""Carries out runs in the background: builds the spec of the run's job, hands it to the
runner for that kind of job and records the outcome on the run.

The control plane only knows about runs it started itself. One that was going when the
control plane stopped is lost, so at startup `fail_interrupted` closes it.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.connections.service import login_of
from control_plane.errors import AppError
from control_plane.pipelines.models import Pipeline
from control_plane.pipelines.spec import pipeline_spec
from control_plane.ports import JobRunner, RunOutcome
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import ACTIVE_STATUSES, Run, RunStatus
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from control_plane.transformations.spec import transformation_spec

logger = logging.getLogger(__name__)

OpenDb = Callable[[], AbstractAsyncContextManager[AsyncSession]]


class RunLauncher:
    def __init__(
        self,
        open_db: OpenDb,
        *,
        ingest_runner: JobRunner,
        dbt_runner: JobRunner,
        secret_box: SecretBox,
        environment: RunEnvironment,
    ) -> None:
        self.open_db = open_db
        self.ingest_runner = ingest_runner
        self.dbt_runner = dbt_runner
        self.secret_box = secret_box
        self.environment = environment
        # Keeps the tasks referenced, so they are not garbage collected while they run.
        self._tasks: set[asyncio.Task[None]] = set()

    def start(self, run_id: UUID) -> None:
        """Carries out the queued run in the background. Returns at once."""
        task = asyncio.get_running_loop().create_task(self._execute(run_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def wait(self) -> None:
        """Until every run started here has finished. For tests."""
        while self._tasks:
            await asyncio.gather(*self._tasks)

    async def fail_interrupted(self) -> None:
        """Closes the runs a previous control plane left queued or running."""
        async with self.open_db() as session:
            result = await session.execute(
                update(Run)
                .where(Run.status.in_(ACTIVE_STATUSES))
                .values(
                    status=RunStatus.FAILED,
                    error="Interrupted: the control plane stopped during the run",
                    finished_at=datetime.now(UTC),
                )
            )
            await session.commit()
        count = getattr(result, "rowcount", 0)
        if count:
            logger.warning("Marked %s interrupted runs as failed", count)

    async def _execute(self, run_id: UUID) -> None:
        try:
            begun = await self._begin(run_id)
            if isinstance(begun, RunOutcome):
                outcome = begun
            else:
                runner, spec = begun
                outcome = await runner.run(spec)
            await self._finish(run_id, outcome)
        except Exception:
            logger.exception("Run %s could not be carried out", run_id)

    async def _begin(self, run_id: UUID) -> tuple[JobRunner, dict[str, Any]] | RunOutcome:
        """Marks the run as running and picks its runner and spec, or the outcome if it
        cannot start."""
        async with self.open_db() as session:
            run = await session.get(Run, run_id)
            if run is None:
                raise LookupError(f"Run {run_id} does not exist")
            run.status = RunStatus.RUNNING
            run.started_at = datetime.now(UTC)
            await session.commit()

            try:
                if run.pipeline_id is not None:
                    pipeline = await session.get_one(Pipeline, run.pipeline_id)
                    return self.ingest_runner, await self._pipeline_spec(pipeline)
                if run.transformation_id is not None:
                    transformation = await session.get_one(Transformation, run.transformation_id)
                    spec = await self._transformation_spec(session, transformation)
                    return self.dbt_runner, spec
            except RunCannotStart as exc:
                return RunOutcome(status="failed", error=str(exc))
            raise LookupError(f"Run {run_id} belongs to no job")

    async def _pipeline_spec(self, pipeline: Pipeline) -> dict[str, Any]:
        _check_active(pipeline.catalog)
        try:
            login = login_of(pipeline.connection, self.secret_box)
        except ValueError:
            raise RunCannotStart(
                f"The password of connection '{pipeline.connection.slug}' cannot be "
                "decrypted: enter it again"
            ) from None
        # The ingest runner runs beside the control plane: the IdP's own token endpoint.
        auth = await self._catalog_auth(None)
        return pipeline_spec(pipeline, login, self.environment, auth)

    async def _transformation_spec(
        self, session: AsyncSession, transformation: Transformation
    ) -> dict[str, Any]:
        _check_active(transformation.catalog)
        token = None
        if transformation.sealed_git_token is not None:
            try:
                secrets = self.secret_box.open(
                    transformation.sealed_git_token, transformation.id.bytes
                )
            except ValueError:
                raise RunCannotStart(
                    f"The access token of transformation '{transformation.slug}' cannot be "
                    "decrypted: enter it again"
                ) from None
            token = secrets["token"]
        # Every active catalog of the project: models may read sources from any of them.
        catalogs = await session.scalars(
            select(Catalog)
            .where(
                Catalog.project_id == transformation.project_id,
                Catalog.status == CatalogStatus.ACTIVE,
            )
            .order_by(Catalog.slug)
        )
        # Spark reaches the IdP from where it runs.
        auth = await self._catalog_auth(self.environment.spark_token_url)
        return transformation_spec(transformation, catalogs.all(), token, self.environment, auth)

    async def _catalog_auth(self, token_url: str | None) -> dict[str, Any] | None:
        """The control plane's client credentials, for the runner (or Spark) to get its
        own tokens for the catalog server with. `token_url` overrides the IdP's own."""
        oidc = self.environment.oidc
        if oidc is None:
            return None
        try:
            metadata = await oidc.metadata()
        except AppError as exc:
            raise RunCannotStart(str(exc)) from None
        return {
            "token_url": token_url or metadata.token_endpoint,
            "client_id": oidc.config.client_id,
            "client_secret": oidc.config.client_secret,
            # Without a scope, Iceberg clients ask for their own ("catalog"), which IdPs
            # such as Keycloak refuse. openid is one every OpenID Connect IdP knows.
            "scope": self.environment.token_scope or "openid",
        }

    async def _finish(self, run_id: UUID, outcome: RunOutcome) -> None:
        async with self.open_db() as session:
            run = await session.get(Run, run_id)
            if run is None:
                return
            run.status = RunStatus(outcome.status)
            if run.pipeline_id is not None and outcome.status == "succeeded":
                run.tables = [{"name": t.name, "rows": t.rows} for t in outcome.tables]
            if run.transformation_id is not None:
                run.commit_sha = outcome.commit
                # Failed runs too: their nodes tell which ones failed.
                run.nodes = [asdict(node) for node in outcome.nodes]
            run.error = outcome.error
            run.finished_at = datetime.now(UTC)
            await session.commit()


class RunCannotStart(Exception):
    """The run's job cannot be carried out as it is. The message is safe to show."""


def _check_active(catalog: Catalog) -> None:
    if catalog.status != CatalogStatus.ACTIVE:
        raise RunCannotStart(f"Catalog '{catalog.slug}' is not active")
