"""The run queue, as the control plane uses it: queue a run, ask one to stop, read its log.

The orchestrator does the rest: it claims queued runs, runs them and records how they
went. A NOTIFY tells it about a new run or a cancel at once; it also looks on its own.
"""

from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.errors import ConflictError
from control_plane.runs.models import CANCEL_CHANNEL, QUEUED_CHANNEL, Run, RunLog, RunStatus


async def enqueue(session: AsyncSession, run: Run, *, already_queued: str) -> Run:
    """Adds the run to the queue. Raises ConflictError(already_queued) when its target
    already has a run waiting: that one will do."""
    session.add(run)
    try:
        await session.flush()
    except IntegrityError:
        # The partial unique index: the target already has a queued run.
        await session.rollback()
        raise ConflictError(already_queued) from None
    # Sent when the transaction commits, so the orchestrator finds the run.
    await session.execute(select(func.pg_notify(QUEUED_CHANNEL, str(run.id))))
    await session.commit()
    # Its accounts, read now: the API shows them, and nothing may be read lazily later.
    await session.refresh(run, ["started_by", "run_as"])
    return run


async def cancel(session: AsyncSession, run: Run) -> Run:
    """A queued run is cancelled at once. A running one is asked to stop: the
    orchestrator stops its runner and marks it cancelled. Raises ConflictError when the
    run has ended already."""
    # Conditional updates: the orchestrator may claim or finish the run meanwhile.
    dequeued = await session.scalar(
        update(Run)
        .where(Run.id == run.id, Run.status == RunStatus.QUEUED)
        .values(status=RunStatus.CANCELLED, finished_at=func.now())
        .returning(Run.id)
        .execution_options(synchronize_session=False)
    )
    if dequeued is None:
        asked = await session.scalar(
            update(Run)
            .where(Run.id == run.id, Run.status == RunStatus.RUNNING)
            .values(cancel_requested_at=func.coalesce(Run.cancel_requested_at, func.now()))
            .returning(Run.id)
            .execution_options(synchronize_session=False)
        )
        if asked is None:
            # Nothing was changed: the run is neither queued nor running.
            raise ConflictError(f"Run {run.id} has ended already")
        await session.execute(select(func.pg_notify(CANCEL_CHANNEL, str(run.id))))
    await session.commit()
    await session.refresh(run)
    return run


async def logs(session: AsyncSession, run: Run, *, after: int, limit: int) -> Sequence[RunLog]:
    """The run's log, in order, from the piece after `after` on."""
    result = await session.scalars(
        select(RunLog)
        .where(RunLog.run_id == run.id, RunLog.seq > after)
        .order_by(RunLog.seq)
        .limit(limit)
    )
    return result.all()
