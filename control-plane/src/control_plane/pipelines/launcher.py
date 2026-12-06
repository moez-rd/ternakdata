"""Carries out runs in the background: builds the runner's spec, hands it to the
IngestRunner and records the outcome on the run.

The control plane only knows about runs it started itself. One that was going when the
control plane stopped is lost, so at startup `fail_interrupted` closes it.
"""

import asyncio
import logging
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import OidcClient
from control_plane.catalogs.models import CatalogStatus
from control_plane.connections.service import login_of
from control_plane.errors import AppError
from control_plane.pipelines.models import ACTIVE_STATUSES, Pipeline, Run, RunStatus
from control_plane.ports import IngestRunner, PostgresLogin, RunOutcome
from control_plane.sealing import SecretBox

logger = logging.getLogger(__name__)

OpenDb = Callable[[], AbstractAsyncContextManager[AsyncSession]]


@dataclass(frozen=True)
class RunEnvironment:
    """Where runs write, as the runner reaches it from beside the control plane."""

    catalog_uri: str
    storage_endpoint: str
    storage_region: str
    storage_access_key: str
    storage_secret_key: str = field(repr=False)
    # The runner signs in to the catalog server as the control plane does: with its
    # client credentials. None without an IdP.
    oidc: OidcClient | None = None
    token_scope: str | None = None


class RunLauncher:
    def __init__(
        self,
        open_db: OpenDb,
        runner: IngestRunner,
        secret_box: SecretBox,
        environment: RunEnvironment,
    ) -> None:
        self.open_db = open_db
        self.runner = runner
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
            outcome = begun if isinstance(begun, RunOutcome) else await self.runner.run(begun)
            await self._finish(run_id, outcome)
        except Exception:
            logger.exception("Run %s could not be carried out", run_id)

    async def _begin(self, run_id: UUID) -> dict[str, Any] | RunOutcome:
        """Marks the run as running and builds its spec, or the outcome if it cannot start."""
        async with self.open_db() as session:
            run = await session.get(Run, run_id)
            if run is None:
                raise LookupError(f"Run {run_id} does not exist")
            pipeline = await session.get(Pipeline, run.pipeline_id)
            if pipeline is None:
                raise LookupError(f"Pipeline {run.pipeline_id} does not exist")
            run.status = RunStatus.RUNNING
            run.started_at = datetime.now(UTC)
            await session.commit()

            if pipeline.catalog.status != CatalogStatus.ACTIVE:
                return RunOutcome(
                    status="failed", error=f"Catalog '{pipeline.catalog.slug}' is not active"
                )
            try:
                login = login_of(pipeline.connection, self.secret_box)
            except ValueError:
                return RunOutcome(
                    status="failed",
                    error=f"The password of connection '{pipeline.connection.slug}' cannot be "
                    "decrypted: enter it again",
                )
            try:
                catalog_auth = await self._catalog_auth()
            except AppError as exc:
                return RunOutcome(status="failed", error=str(exc))
            return build_spec(pipeline, login, self.environment, catalog_auth)

    async def _catalog_auth(self) -> dict[str, Any] | None:
        oidc = self.environment.oidc
        if oidc is None:
            return None
        metadata = await oidc.metadata()
        return {
            "token_url": metadata.token_endpoint,
            "client_id": oidc.config.client_id,
            "client_secret": oidc.config.client_secret,
            # Without a scope, pyiceberg asks for its own ("catalog"), which IdPs such as
            # Keycloak refuse. openid is one every OpenID Connect IdP knows.
            "scope": self.environment.token_scope or "openid",
        }

    async def _finish(self, run_id: UUID, outcome: RunOutcome) -> None:
        async with self.open_db() as session:
            run = await session.get(Run, run_id)
            if run is None:
                return
            run.status = RunStatus(outcome.status)
            run.tables = (
                [{"name": t.name, "rows": t.rows} for t in outcome.tables]
                if outcome.status == "succeeded"
                else None
            )
            run.error = outcome.error
            run.finished_at = datetime.now(UTC)
            await session.commit()


def build_spec(
    pipeline: Pipeline,
    login: PostgresLogin,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any] | None,
) -> dict[str, Any]:
    """The runner's RunSpec (runner/src/runner/spec.py) for one run. Holds secrets."""
    catalog = pipeline.catalog
    return {
        "pipeline": pipeline.runner_name,
        "source": {
            "kind": "postgres",
            "host": login.host,
            "port": login.port,
            "database": login.database,
            "user": login.user,
            "password": login.password,
            "sslmode": login.sslmode,
            "db_schema": pipeline.source_schema,
        },
        "tables": pipeline.tables,
        "target": {
            "catalog_uri": environment.catalog_uri,
            # Lakekeeper finds a warehouse by its project and name.
            "warehouse": f"{catalog.project_id}/{catalog.slug}",
            "namespace": pipeline.namespace,
            "bucket": catalog.bucket,
            "auth": catalog_auth,
        },
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": environment.storage_access_key,
            "secret_key": environment.storage_secret_key,
        },
    }
