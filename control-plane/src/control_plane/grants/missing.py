"""Which grants a service account lacks for what runs as it: the warnings on targets and query
endpoints, before a run or a call fails for them."""

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.grants.access import Reach, reaches_of
from control_plane.grants.schemas import GrantObject, MissingGrantRead
from control_plane.issuer.subjects import Access, ProjectSubject
from control_plane.ports import Namespace
from control_plane.users.models import User
from control_plane.volumes.models import Volume


@dataclass(frozen=True)
class Need:
    """Access to all of a namespace, or only to a table or volume in it."""

    access: Access
    catalog: Catalog
    namespace: Namespace
    table: str | None = None
    volume: Volume | None = None
    # The other table that the name may mean, by its namespace and name: access to one is enough.
    or_table: tuple[Namespace, str] | None = None

    @classmethod
    def of_volume(cls, access: Access, volume: Volume) -> Need:
        return cls(access, volume.catalog, (volume.namespace,), volume=volume)

    def met_by(self, reach: Reach) -> bool:
        if self.volume is not None and self.volume.id in reach.volumes:
            return True
        if self.or_table is not None and reach.covers(*self.or_table):
            return True
        return reach.covers(self.namespace, self.table)

    @property
    def where(self) -> str:
        """The kind of object and its name, as in namespace 'lab.raw'."""
        kind = "volume" if self.volume else "table" if self.table else "namespace"
        inside = self.volume.name if self.volume else self.table
        names = (self.catalog.sql_name, *self.namespace, *((inside,) if inside else ()))
        return f"{kind} '{'.'.join(names)}'"

    @property
    def object(self) -> GrantObject:
        """What to give the access on: the object, or the catalog when no grant can hold its
        name."""
        try:
            return GrantObject(
                catalog=self.catalog.sql_name,
                namespace=list(self.namespace),
                table=self.table,
                volume=self.volume.name if self.volume else None,
            )
        except ValidationError:
            return GrantObject(catalog=self.catalog.sql_name)


@dataclass(frozen=True)
class RunsAs:
    """What runs as an account, by what it needs. The account is one of the project."""

    account: User
    needs: Sequence[Need]


def no_access(account: str, access: Access, where: str) -> str:
    """Says which grant is missing. `where` is as Need.where gives it."""
    return (
        f"Service account '{account}' has no {access} access to {where}. An owner "
        "of the project can give it on the Access page"
    )


async def missing_grants[K](
    session: AsyncSession, project_id: uuid.UUID, all_: Mapping[K, RunsAs]
) -> dict[K, list[MissingGrantRead]]:
    """What the account of each lacks, by the same keys. A grant that waits for its object, or
    for the catalog server, is not missing. Needs in a catalog that is not active are left out:
    nothing runs there, and nothing in it can be given."""
    active = {
        key: [need for need in each.needs if need.catalog.status == CatalogStatus.ACTIVE]
        for key, each in all_.items()
    }
    # One look per account and access, however many run as it.
    catalogs: dict[tuple[uuid.UUID, Access], dict[uuid.UUID, Catalog]] = {}
    for key, needs in active.items():
        for need in needs:
            asked = catalogs.setdefault((all_[key].account.id, need.access), {})
            asked[need.catalog.id] = need.catalog
    reaches = {}
    for (account_id, access), asked in catalogs.items():
        subject = ProjectSubject(project_id, account_id, access, is_service_account=True)
        reaches[account_id, access] = await reaches_of(
            session, subject, access, asked.values(), waiting=True
        )

    def missing(account: User, needs: Sequence[Need]) -> list[MissingGrantRead]:
        return [
            MissingGrantRead(
                access=need.access,
                object=need.object,
                message=no_access(account.name or str(account.id), need.access, need.where),
            )
            for need in needs
            if not need.met_by(reaches[account.id, need.access][need.catalog.id])
        ]

    return {key: missing(all_[key].account, needs) for key, needs in active.items()}
