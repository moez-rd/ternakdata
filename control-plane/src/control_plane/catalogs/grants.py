"""Grants of people and service accounts on the catalogs of a project.

Everyone who works in a project may read all its catalogs (access.py), and the runs of a
service account write them too. The grant that lets the catalog server know is made at the
first use, just before the first token of a subject for a catalog is issued. So a new
member, service account or catalog needs no step of its own, and neither does a platform
admin in a project they are not a member of.
"""

from collections.abc import Iterable
from uuid import UUID

from control_plane.issuer.subjects import ProjectSubject
from control_plane.ports import CatalogServer


class ProjectGrants:
    """Makes the grants, and remembers them in memory: later uses cost nothing, and after a
    restart the first use asks the catalog server again."""

    def __init__(self, catalog_server: CatalogServer) -> None:
        self._catalog_server = catalog_server
        self._made: set[tuple[UUID, ProjectSubject]] = set()

    async def ensure(self, subject: ProjectSubject, catalog_ids: Iterable[UUID]) -> None:
        """Grants `subject` its access to these catalogs, which are active ones of its
        project. Call it before issuing a token for `subject`."""
        for catalog_id in catalog_ids:
            grant = (catalog_id, subject)
            if grant not in self._made:
                await self._catalog_server.grant_subject(catalog_id, subject)
                self._made.add(grant)
