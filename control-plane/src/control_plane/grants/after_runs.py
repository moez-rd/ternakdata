"""Puts access right after runs.

On the catalog server, a run's service account owns what the run creates, which gives access
without a grant. And a table that is dropped and created again has lost the access that grants
gave to it. So once a run ended, in any way, the catalogs it may have changed are checked.
"""

import logging
from uuid import UUID

import anyio
from sqlalchemy import or_, select, text, update

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import OpenDb
from control_plane.grants.applier import AccessApplier
from control_plane.grants.models import Grant
from control_plane.groups.models import GroupMember
from control_plane.issuer.subjects import Access
from control_plane.ports import CatalogServer, CatalogServerError
from control_plane.runs.models import ACCESS_TO_CHECK, Run
from control_plane.targets.models import Target

logger = logging.getLogger(__name__)

# How often to look for runs that ended.
INTERVAL = 1.0
MAX_WAIT = 30.0
# How long a run waits for the check before it: the orchestrator gives up on the spec after 60.
START_TIMEOUT = 30.0


async def check_project(applier: AccessApplier, project_id: UUID) -> int:
    """Checks the catalogs that the project's ended runs may have changed, and commits.
    Returns how many runs. It does not rest between objects, as the full check does: until its
    turn, what a run created is the run's, and closed to those who were given it.

    Two at once share the work: each leaves out what the other did."""
    session = applier.session
    # Before the catalogs are listed: a run that ends later is for the next check.
    ended = (
        await session.execute(
            select(Run.id, Run.run_as_id, Target.catalog_id)
            .join(Target, Target.id == Run.target_id)
            .where(Target.project_id == project_id, text(ACCESS_TO_CHECK))
        )
    ).all()
    if not ended:
        await session.commit()
        return 0
    accounts = {run.run_as_id for run in ended}
    groups = select(GroupMember.group_id).where(
        GroupMember.project_id == project_id, GroupMember.user_id.in_(accounts)
    )
    writable = select(Grant.catalog_id).where(
        or_(Grant.user_id.in_(accounts), Grant.group_id.in_(groups)),
        Grant.access == Access.WRITE,
        Grant.volume_id.is_(None),
    )
    catalogs = await session.scalars(
        select(Catalog.id)
        .where(
            Catalog.project_id == project_id,
            Catalog.status == CatalogStatus.ACTIVE,
            # The target's too, if it has one: the account may have lost its write access since.
            or_(
                Catalog.id.in_(writable),
                Catalog.id.in_({run.catalog_id for run in ended if run.catalog_id is not None}),
            ),
        )
        .order_by(Catalog.id)
    )
    failed = False
    for catalog_id in catalogs.all():
        async for batch in applier.check_catalog(project_id, catalog_id):
            failed = failed or batch.failed
    if failed:
        raise CatalogServerError("Some objects were refused")
    await applier.lock()
    await session.execute(
        update(Run).where(Run.id.in_([run.id for run in ended])).values(access_checked=True)
    )
    await session.commit()
    return len(ended)


async def check_ended_runs(
    open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
) -> bool:
    """Checks every project that has ended runs to check. Returns whether all of it worked: a
    project that failed does not hold up the others."""
    async with open_db() as session:
        projects = await session.scalars(
            select(Target.project_id)
            .join(Run, Run.target_id == Target.id)
            .where(text(ACCESS_TO_CHECK))
            .distinct()
        )
        project_ids = projects.all()
    done = True
    for project_id in project_ids:
        try:
            async with open_db() as session:
                applier = AccessApplier(session, catalog_server, login_enabled=login_enabled)
                runs = await check_project(applier, project_id)
            logger.info("Access checked after %d run(s) of project %s", runs, project_id)
        except CatalogServerError as exc:
            logger.warning("Access not checked yet after runs of project %s: %s", project_id, exc)
            done = False
        except Exception:
            logger.exception("Access could not be checked after runs of project %s", project_id)
            done = False
    return done


async def keep_checking_ended_runs(
    open_db: OpenDb, catalog_server: CatalogServer, *, login_enabled: bool
) -> None:
    """Runs check_ended_runs for as long as the control plane runs; less often while it
    fails."""
    wait = INTERVAL
    while True:
        try:
            done = await check_ended_runs(open_db, catalog_server, login_enabled=login_enabled)
        except Exception:
            logger.exception("Could not look for runs that ended")
            done = False
        wait = INTERVAL if done else min(wait * 2, MAX_WAIT)
        await anyio.sleep(wait)


async def check_before_run(
    open_db: OpenDb, catalog_server: CatalogServer, run_id: UUID, *, login_enabled: bool
) -> None:
    """Checks what ended before this run in its project. It may read what they made: a job's
    after trigger starts it at once. If that fails or takes too long, the run starts anyway."""
    try:
        with anyio.fail_after(START_TIMEOUT):
            async with open_db() as session:
                project_id = await session.scalar(
                    select(Target.project_id)
                    .join(Run, Run.target_id == Target.id)
                    .where(text(ACCESS_TO_CHECK))
                    .where(
                        Target.project_id
                        == select(Target.project_id)
                        .join(Run, Run.target_id == Target.id)
                        .where(Run.id == run_id)
                        .scalar_subquery()
                    )
                    .limit(1)
                )
                if project_id is not None:
                    applier = AccessApplier(session, catalog_server, login_enabled=login_enabled)
                    await check_project(applier, project_id)
    except Exception:
        logger.exception("Access could not be checked before run %s", run_id)
