"""What the service accounts of a project have on its catalogs, on the catalog server.

A service account reads every catalog of its project, and its runs write them too: no grants
decide on that yet, as they do for people (grants/). The catalog server learns of it at the
first use, just before the first token of an account for a catalog is issued.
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
        project. Call it before issuing a token for `subject`. A person has access through
        the project's roles already (grants/applier.py)."""
        if not subject.is_service_account:
            return
        for catalog_id in catalog_ids:
            grant = (catalog_id, subject)
            if grant not in self._made:
                await self._catalog_server.grant_subject(catalog_id, subject)
                self._made.add(grant)
