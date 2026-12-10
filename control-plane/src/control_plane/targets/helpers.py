import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import ConflictError, InvalidRequestError
from control_plane.jobs.models import Job, JobTrigger
from control_plane.projects.models import Project
from control_plane.runs.models import ACTIVE_STATUSES, Run
from control_plane.targets.models import Target


async def find_active_catalog(session: AsyncSession, project: Project, slug: str) -> Catalog:
    catalog = await session.scalar(
        select(Catalog).where(Catalog.project_id == project.id, Catalog.slug == slug)
    )
    if catalog is None:
        raise InvalidRequestError(f"Project '{project.slug}' has no catalog '{slug}'")
    if catalog.status != CatalogStatus.ACTIVE:
        raise InvalidRequestError(f"Catalog '{slug}' is not active")
    return catalog


async def ensure_no_active_run(session: AsyncSession, target: Target) -> None:
    active = await session.scalar(
        select(Run.id).where(Run.target_id == target.id, Run.status.in_(ACTIVE_STATUSES))
    )
    if active is not None:
        raise ConflictError(f"{target.label} has a run in progress: wait for it to end")


async def check_starts_no_job(session: AsyncSession, target: Target) -> None:
    """Refuses deletion while after triggers of other targets' jobs point at `target`:
    deleting it would take those triggers away unseen."""
    slugs = (
        await session.scalars(
            select(Job.slug)
            .join(JobTrigger, JobTrigger.job_id == Job.id)
            .where(
                JobTrigger.after_target_id == target.id,
                Job.target_id != target.id,
            )
            .distinct()
            .order_by(Job.slug)
        )
    ).all()
    if slugs:
        raise ConflictError(
            f"{target.label} starts jobs {', '.join(slugs)}: remove their after "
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
