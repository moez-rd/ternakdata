"""Ends what a platform restored from a backup must not go on with.

scripts/restore.sh runs it once, after PostgreSQL is back and before the control plane starts:
`python -m control_plane.restore`, with `--revoke-tokens` to revoke every service account token.
It reads the control plane's settings, and prints what it ended.
"""

import argparse
import asyncio
from typing import Any, cast

from sqlalchemy import CursorResult, Delete, Update, delete, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.sessions import UserSession
from control_plane.backups.models import BackupItem, BackupStatus
from control_plane.db import create_engine_and_sessions
from control_plane.issuer.models import SigningKey
from control_plane.oauth.models import Authorization, ConnectedApp
from control_plane.runs.models import ACTIVE_STATUSES, Run, RunStatus
from control_plane.service_accounts.models import ServiceAccountToken
from control_plane.settings import get_settings


async def end_what_ran(session: AsyncSession, *, revoke_tokens: bool) -> list[str]:
    """Cancels runs and signs everybody out, all or nothing. Returns what it did, a line each."""

    async def change(statement: Update | Delete) -> int:
        result = await session.execute(statement.execution_options(synchronize_session=False))
        return cast(CursorResult[Any], result).rowcount

    # The containers of the running ones are gone. Only the orchestrator retries a run, when it
    # fails: left as running, the orchestrator would find them lost and do so.
    runs = await change(
        update(Run)
        .where(Run.status.in_(ACTIVE_STATUSES))
        .values(status=RunStatus.CANCELLED, finished_at=func.now(), lease_expires_at=None)
    )
    sessions = await change(delete(UserSession))
    # With an app go its tokens and the consent that was given to it, which may have been
    # withdrawn since the backup.
    apps = await change(delete(ConnectedApp))
    await change(delete(Authorization))
    # No token that the issuer signed counts any longer. It makes a new key at its next start.
    await change(delete(SigningKey))
    # Asked for on the old server. What ran there, the backup service puts right when it starts.
    await change(
        update(BackupItem)
        .where(BackupItem.status == BackupStatus.QUEUED)
        .values(
            status=BackupStatus.FAILED,
            finished_at=func.now(),
            error="It waited when the backup was made that this server was restored from.",
        )
    )
    done = [
        f"Runs cancelled, which waited or ran: {runs}",
        f"Sessions in the console ended: {sessions}",
        f"AI agents signed out: {apps}",
    ]
    if revoke_tokens:
        tokens = await change(
            update(ServiceAccountToken)
            .where(ServiceAccountToken.revoked_at.is_(None))
            .values(revoked_at=func.now())
        )
        done.append(f"Service account tokens revoked: {tokens}")
    await session.commit()
    return done


async def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m control_plane.restore")
    parser.add_argument("--revoke-tokens", action="store_true")
    arguments = parser.parse_args()
    engine, open_session = create_engine_and_sessions(get_settings().database_url)
    async with open_session() as session:
        for line in await end_what_ran(session, revoke_tokens=arguments.revoke_tokens):
            print(line)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
