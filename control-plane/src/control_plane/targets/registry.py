"""Single dispatch seam for runnable targets: parameter checks, queueing, and run specs."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import require_use
from control_plane.auth.principal import Principal
from control_plane.errors import InvalidRequestError, UnreadableSecretError
from control_plane.ingestions.execution import INGESTION_EXECUTOR
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import ObjectStorage
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import Run
from control_plane.scripts.execution import SCRIPT_EXECUTOR
from control_plane.sealing import SecretBox
from control_plane.service_accounts.run_as import account_disabled
from control_plane.targets.execution import (
    MissingGrant,
    RunCannotStart,
    RunContext,
    RunnerSpec,
    TargetExecutor,
    enqueue_run,
)
from control_plane.targets.models import Target, TargetKind
from control_plane.transformations.execution import TRANSFORMATION_EXECUTOR

EXECUTORS: dict[TargetKind, TargetExecutor[Any]] = {
    TargetKind.INGESTION: INGESTION_EXECUTOR,
    TargetKind.TRANSFORMATION: TRANSFORMATION_EXECUTOR,
    TargetKind.SCRIPT: SCRIPT_EXECUTOR,
}


def validate_parameters(
    target: Target, parameters: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """Validates and normalizes run parameters for `target`."""
    executor = EXECUTORS.get(target.kind)
    if executor is None:
        raise InvalidRequestError(f"Unsupported target kind: {target.kind}")
    return executor.validate_parameters(target, parameters or {})


async def start_run(
    session: AsyncSession,
    target: Target,
    parameters: Mapping[str, Any] | None = None,
    *,
    principal: Principal,
) -> Run:
    """Validates `parameters` for `target` and queues a manual run for a member of its project.
    Any but the default ones need use permission on the account it runs as."""
    defaults = _default_parameters(target)
    if defaults is None:
        await require_use(
            session, principal, target.run_as, f"run {target.label}, which needs parameter values"
        )
    checked = validate_parameters(target, parameters)
    if defaults is not None and checked != defaults:
        await require_use(
            session, principal, target.run_as, f"run {target.label} with other parameters"
        )
    return await enqueue_run(session, target, checked, started_by_id=principal.user_id)


def _default_parameters(target: Target) -> dict[str, Any] | None:
    """The checked parameters of an empty request; None when a parameter has no default."""
    try:
        return validate_parameters(target)
    except InvalidRequestError:
        return None


async def build_spec(
    session: AsyncSession,
    run: Run,
    secret_box: SecretBox,
    environment: RunEnvironment,
    issuer: Issuer,
    object_storage: ObjectStorage,
) -> RunnerSpec:
    """The runner for the run, and its spec. Records on the run the account it runs as, the
    target's when it starts, also when the run then cannot start: the account says who sees
    why, and the grant it misses. Records the version of its code and the file it runs too: commit
    after.

    Raises RunCannotStart when the target cannot be run, saying why.
    """
    target = await session.get(Target, run.target_id)
    executor = EXECUTORS.get(target.kind) if target is not None else None
    if target is None or executor is None:
        raise RunCannotStart("The run belongs to no runnable target")
    account = run.run_as = run.run_as or target.run_as
    run.missing_grant = None
    await session.commit()
    if not account.enabled:
        raise RunCannotStart(account_disabled(target.label, account))
    context = RunContext(
        session=session,
        run=run,
        subject=ProjectSubject(
            target.project_id, account.id, Access.WRITE, is_service_account=True
        ),
        secret_box=secret_box,
        environment=environment,
        issuer=issuer,
        object_storage=object_storage,
    )
    try:
        return await executor.build_spec(target, context)
    except MissingGrant as exc:
        run.missing_grant = str(exc)
        await session.commit()
        raise
    except UnreadableSecretError as exc:
        raise RunCannotStart(str(exc)) from None
