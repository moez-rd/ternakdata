import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import NotFoundError
from control_plane.ports import RunOutputStorage
from control_plane.runs import queue
from control_plane.runs.models import Run, RunLog
from control_plane.runs.outputs import read_output
from control_plane.targets.models import Target, TargetKind


class RunService:
    """Inspecting, cancelling and reading logs of runs within a project.

    Every member of the project may inspect runs, read their logs and cancel them,
    regardless of which target kind the run belongs to.
    """

    def __init__(
        self, session: AsyncSession, run_outputs: RunOutputStorage, principal: Principal
    ) -> None:
        self.session = session
        self.run_outputs = run_outputs
        self.principal = principal

    async def list(
        self,
        project_slug: str,
        *,
        kind: TargetKind | None = None,
        target_slug: str | None = None,
        limit: int = 20,
    ) -> Sequence[Run]:
        """The latest runs in the project first, optionally filtered by target."""
        project = await find_project(self.session, self.principal, project_slug)
        query = (
            select(Run)
            .join(Target, Target.id == Run.target_id)
            .where(Target.project_id == project.id)
        )
        if kind is not None:
            query = query.where(Target.kind == kind)
        if target_slug is not None:
            query = query.where(Target.slug == target_slug)
        result = await self.session.scalars(
            query.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)
        )
        return result.all()

    async def get(self, project_slug: str, run_id: uuid.UUID) -> Run:
        project = await find_project(self.session, self.principal, project_slug)
        run = await self.session.scalar(
            select(Run)
            .join(Target, Target.id == Run.target_id)
            .where(Run.id == run_id, Target.project_id == project.id)
        )
        if run is None:
            raise NotFoundError(f"Run {run_id} not found in project '{project_slug}'")
        return run

    async def cancel(self, project_slug: str, run_id: uuid.UUID) -> Run:
        """Cancels a queued run, or asks a running one to stop."""
        return await queue.cancel(self.session, await self.get(project_slug, run_id))

    async def output(self, project_slug: str, run_id: uuid.UUID) -> tuple[Run, Target, bytes]:
        """The output the run kept, with the run and its target. Raises
        RunOutputNotFoundError when it kept none."""
        run = await self.get(project_slug, run_id)
        target = await self.session.get_one(Target, run.target_id)
        return run, target, await read_output(self.run_outputs, run, target)

    async def logs(
        self, project_slug: str, run_id: uuid.UUID, *, after: int, limit: int
    ) -> Sequence[RunLog]:
        run = await self.get(project_slug, run_id)
        return await queue.logs(self.session, run, after=after, limit=limit)
