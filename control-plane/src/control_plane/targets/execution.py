"""Shared execution contracts, context, and lifecycle helpers for runnable targets."""

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import ConflictError, InvalidRequestError
from control_plane.grants.access import reachable_by, volume_reachable_by
from control_plane.grants.losses import LossWaitsError, loss_waits
from control_plane.grants.missing import Need, RunsAs, missing_grants, no_access
from control_plane.grants.schemas import MissingGrantRead
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.jobs.models import Job, JobTrigger
from control_plane.names import Names
from control_plane.ports import ObjectStorage, StorageKeys
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import ACTIVE_STATUSES, Run, RunCause, RunStatus
from control_plane.runs.tokens import issue_run_token
from control_plane.sealing import SecretBox
from control_plane.service_accounts.run_as import account_disabled
from control_plane.targets.models import RunParameters, Target, TargetKind
from control_plane.volumes.models import Volume


class RunCannotStart(Exception):
    """The run's target cannot be run as it is. The message is safe to show."""


class MissingGrant(RunCannotStart):
    """The run's account may not write where its target writes, or read the volume it reads. The
    message holds no data: every
    member of the project may see it."""

    def __init__(self, account: str, access: Access, where: str) -> None:
        """`where`: the kind of object and its name, as in namespace 'lab.raw'."""
        super().__init__(no_access(account, access, where))


class Internet(StrEnum):
    """How long a run's container may reach the internet. Besides, it reaches only the
    control plane, the catalog server and the object storage."""

    # The whole run: ingestions read outside systems.
    RUN = "run"
    # Only while the runner fetches the code (a Git repository, dbt packages): the
    # orchestrator takes the run off the internet before any of the code runs.
    FETCH = "fetch"


@dataclass(frozen=True)
class RunnerSpec:
    """What the orchestrator starts for a run."""

    # The runner, `<runner>-runner` in the runner image.
    runner: str
    internet: Internet
    # Holds secrets: never log it.
    spec: dict[str, Any]
    # The hash of a built environment, mounted read-only into the run's container.
    environment: str | None = None


@dataclass(frozen=True)
class RunContext:
    """Resources a target executor uses to build a run's spec."""

    session: AsyncSession
    run: Run
    # The account the run runs as, writing in its project: whom the run signs in as.
    subject: ProjectSubject
    secret_box: SecretBox
    environment: RunEnvironment
    issuer: Issuer
    object_storage: ObjectStorage

    async def spark(self, catalog: Catalog | None, namespace: str | None) -> dict[str, Any]:
        """The spec's `spark`: every active catalog of the run's project, by name in SQL, and
        where a table named without its catalog and namespace is, if anywhere."""
        catalogs = await self.session.scalars(
            select(Catalog)
            .where(
                Catalog.project_id == self.subject.project_id,
                Catalog.status == CatalogStatus.ACTIVE,
            )
            .order_by(Catalog.sql_name)
        )
        return {
            "catalogs": [
                {
                    "name": each.sql_name,
                    "uri": self.environment.catalog_uri,
                    # Lakekeeper finds a warehouse by its project and name.
                    "warehouse": f"{each.project_id}/{each.sql_name}",
                }
                for each in catalogs
            ],
            "volume_signer_uri": self.environment.volume_signer_uri,
            "default_catalog": catalog.sql_name if catalog else None,
            "default_namespace": namespace,
        }

    async def auth(self) -> dict[str, Any]:
        """The spec's `auth`: the run's one token, which reaches what the grants of its
        account give, and where to renew it. Raises RunCannotStart while a loss of access of
        the account waits."""
        if await loss_waits(self.session, self.subject):
            account = self.run.run_as
            assert account is not None
            raise RunCannotStart(str(LossWaitsError.of_account(account.name or "")))
        token = issue_run_token(
            self.issuer, self.run.id, self.subject, self.environment.run_token_lifetime
        )
        return {"token": token.value, "exchange_url": self.issuer.token_endpoint}

    def require_active(self, catalog: Catalog) -> None:
        if catalog.status != CatalogStatus.ACTIVE:
            raise RunCannotStart(f"Catalog '{catalog.sql_name}' is not active")

    async def require_write(self, catalog: Catalog, namespace: str) -> None:
        """Raises MissingGrant unless the run's account may write all of `namespace`."""
        writes = select(Catalog.id).where(
            Catalog.id == catalog.id, reachable_by(self.subject, Access.WRITE, namespace)
        )
        if await self.session.scalar(writes) is None:
            where = f"namespace '{catalog.sql_name}.{namespace}'"
            raise MissingGrant(self._account, Access.WRITE, where)

    async def require_volume(self, volume: Volume, access: Access) -> None:
        """Raises MissingGrant unless the run's account has `access` to the volume's files."""
        reached = (
            select(Volume.id)
            .join(Catalog, Catalog.id == Volume.catalog_id)
            .where(Volume.id == volume.id, volume_reachable_by(self.subject, access))
        )
        if await self.session.scalar(reached) is None:
            raise MissingGrant(self._account, access, f"volume '{volume.full_name}'")

    @property
    def _account(self) -> str:
        account = self.run.run_as.name if self.run.run_as else None
        return account or str(self.subject.user_id)

    async def storage_keys(self, catalog: Catalog, namespace: str) -> StorageKeys:
        """Temporary object storage keys to `namespace`'s folder in `catalog`'s bucket, only for
        an account that may write the namespace: no grant limits what they do."""
        await self.require_write(catalog, namespace)
        return await self.object_storage.keys_for(
            catalog.bucket, namespace, self.environment.storage_key_lifetime
        )


class TargetExecutor[T: Target](Protocol):
    """Validates run parameters and builds runner specs for one target family."""

    def validate_parameters(self, target: T, parameters: Mapping[str, Any]) -> dict[str, Any]: ...

    async def build_spec(self, target: T, context: RunContext) -> RunnerSpec: ...


# The grants that the run-as account of each target lacks, by the target's id.
type MissingByTarget = dict[uuid.UUID, list[MissingGrantRead]]


async def missing_target_grants[T: Target](
    session: AsyncSession, targets: Sequence[T], needs_of: Callable[[T], Sequence[Need]]
) -> MissingByTarget:
    """What the run-as accounts of these targets of one project lack, by the target's id."""
    if not targets:
        return {}
    return await missing_grants(
        session,
        targets[0].project_id,
        {target.id: RunsAs(target.run_as, needs_of(target)) for target in targets},
    )


def invalid_parameters(target: Target, error: ValidationError) -> InvalidRequestError:
    """Turns a Pydantic ValidationError into an InvalidRequestError for `target`."""
    problems = "; ".join(
        f"{'.'.join(str(part) for part in e['loc']) or 'parameters'}: {e['msg']}"
        for e in error.errors()
    )
    return InvalidRequestError(f"Not valid parameters for {target.label}: {problems}")


def target_names(project_id: uuid.UUID, kind: TargetKind) -> Names:
    return Names(kind.value, Target, (Target.project_id == project_id, Target.kind == kind))


async def find_active_catalog(session: AsyncSession, project: Project, name: str) -> Catalog:
    catalog = await session.scalar(
        select(Catalog).where(Catalog.project_id == project.id, Catalog.sql_name == name)
    )
    if catalog is None:
        raise InvalidRequestError(f"Project '{project.display_name}' has no catalog '{name}'")
    if catalog.status != CatalogStatus.ACTIVE:
        raise InvalidRequestError(f"Catalog '{name}' is not active")
    return catalog


async def ensure_no_active_run(session: AsyncSession, target: Target) -> None:
    active = await session.scalar(
        select(Run.id).where(Run.target_id == target.id, Run.status.in_(ACTIVE_STATUSES))
    )
    if active is not None:
        raise ConflictError(f"{target.label} has a run in progress: wait for it to end")


async def ensure_no_running_run(session: AsyncSession, target: Target) -> None:
    """Refuses while a run is going. One that waits may: it does not start before the commit."""
    statuses = await session.scalars(
        select(Run.status)
        .where(Run.target_id == target.id, Run.status.in_(ACTIVE_STATUSES))
        # The orchestrator skips a locked run.
        .with_for_update()
    )
    if RunStatus.RUNNING in statuses.all():
        raise ConflictError(f"{target.label} has a run in progress: wait for it to end")


async def check_starts_no_job(session: AsyncSession, target: Target) -> None:
    """Refuses deletion while after triggers of other targets' jobs point at `target`:
    deleting it would take those triggers away unseen."""
    names = (
        await session.scalars(
            select(Job.display_name)
            .join(JobTrigger, JobTrigger.job_id == Job.id)
            .where(
                JobTrigger.after_target_id == target.id,
                Job.target_id != target.id,
            )
            .distinct()
            .order_by(Job.display_name)
        )
    ).all()
    if names:
        raise ConflictError(
            f"{target.label} starts jobs {', '.join(names)}: remove their after "
            "triggers on it first"
        )


async def list_target_runs(
    session: AsyncSession, target_id: uuid.UUID, limit: int
) -> Sequence[Run]:
    """The latest runs of a target first."""
    result = await session.scalars(
        select(Run)
        .where(Run.target_id == target_id)
        .order_by(Run.created_at.desc(), Run.id.desc())
        .limit(limit)
    )
    return result.all()


async def enqueue_run(
    session: AsyncSession,
    target: Target,
    parameters: RunParameters,
    *,
    started_by_id: uuid.UUID | None,
    job_id: uuid.UUID | None = None,
    cause: RunCause = RunCause.MANUAL,
) -> Run:
    """Queues a run of `target` with validated `parameters`. Refused while the account it
    would run as is disabled."""
    if not target.run_as.enabled:
        raise ConflictError(account_disabled(target.label, target.run_as))
    run = Run(
        target=target,
        job_id=job_id,
        cause=cause,
        parameters=parameters,
        started_by_id=started_by_id,
    )
    return await queue.enqueue(
        session, run, already_queued=f"{target.label} already has a run waiting"
    )
