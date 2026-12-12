"""Brings the catalog server's grants in line with Ternakdata, once at every start.

Grants are written in the same request that creates a catalog or changes a platform admin,
but a request can stop halfway, so the start repairs what such a request left behind.
"""

import logging

import anyio
from sqlalchemy import select

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.catalogs.service import grant_catalog
from control_plane.db import OpenDb
from control_plane.issuer.subjects import ADMIN_PREFIX, admin_subject
from control_plane.ports import CatalogServer, CatalogServerError
from control_plane.users.models import User

logger = logging.getLogger(__name__)


async def reapply(open_db: OpenDb, catalog_server: CatalogServer) -> None:
    """Grants every active catalog to its subjects, and makes exactly the platform admins
    operators. Idempotent."""
    async with open_db() as session:
        catalog_ids = (
            await session.scalars(select(Catalog.id).where(Catalog.status == CatalogStatus.ACTIVE))
        ).all()
        admin_ids = (await session.scalars(select(User.id).where(User.is_platform_admin))).all()
    for catalog_id in catalog_ids:
        await grant_catalog(catalog_server, catalog_id)
    admins = {admin_subject(user_id) for user_id in admin_ids}
    # Only subjects of platform admins: the control plane is an operator too.
    current = {s for s in await catalog_server.operators() if s.startswith(ADMIN_PREFIX)}
    for subject in admins - current:
        await catalog_server.set_operator(subject, True)
    for subject in current - admins:
        await catalog_server.set_operator(subject, False)
    logger.info(
        "Catalog server grants reapplied: %d catalog(s), %d platform admin(s)",
        len(catalog_ids),
        len(admins),
    )


async def keep_reapplying(
    open_db: OpenDb, catalog_server: CatalogServer, wait: float = 2, max_wait: float = 30
) -> None:
    """`reapply`, tried again until it succeeds: the catalog server may still be starting."""
    while True:
        try:
            await reapply(open_db, catalog_server)
            return
        except CatalogServerError as exc:
            logger.info("Catalog server grants cannot be reapplied yet (%s): trying again", exc)
        await anyio.sleep(wait)
        wait = min(wait * 2, max_wait)
