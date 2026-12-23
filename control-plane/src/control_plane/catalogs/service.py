import uuid
from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus, bucket_name
from control_plane.catalogs.schemas import CatalogCreate, CatalogUpdate
from control_plane.errors import (
    ConflictError,
    ForbiddenError,
    InvalidRequestError,
    NameTakenError,
    NotFoundError,
)
from control_plane.grants.access import Reach, reach_of, reaches_of, reader, visible_to
from control_plane.grants.applier import AccessApplier
from control_plane.grants.service import log_given, new_grant
from control_plane.issuer.subjects import Access
from control_plane.names import Names, commit_named
from control_plane.ports import (
    CatalogObjectNotFoundError,
    CatalogServer,
    CatalogServerError,
    Namespace,
    ObjectStorage,
    ObjectStorageError,
    RunOutputStorage,
    Table,
)
from control_plane.projects.models import Project, ProjectStatus
from control_plane.targets.models import Target, TargetKind
from control_plane.volumes.models import Volume


async def find_catalog(
    session: AsyncSession,
    principal: Principal,
    project_id: str,
    catalog_name: str,
    *,
    owner: bool = False,
) -> Catalog:
    """The catalog, if the caller may read something in it (is an owner, with `owner=True`).
    Else it does not exist for them."""
    project = await find_project(session, principal, project_id, owner=owner)
    catalog = await session.scalar(
        select(Catalog).where(
            visible_to(reader(principal, project.id)), Catalog.sql_name == catalog_name
        )
    )
    if catalog is None:
        raise NotFoundError(f"Catalog '{catalog_name}' not found in project '{project_id}'")
    return catalog


def _not_found(kind: str, catalog: Catalog, path: Namespace) -> CatalogObjectNotFoundError:
    """The same for what is not there and for what the caller may not read."""
    return CatalogObjectNotFoundError(f"{kind} '{'.'.join((catalog.sql_name, *path))}' not found")


def _names(project_id: uuid.UUID) -> Names:
    return Names("catalog", Catalog, (Catalog.project_id == project_id,))


class CatalogService:
    """Catalogs, as the caller (`principal`) may see and change them.

    Members see the catalogs, namespaces and tables that they may read (grants/access.py), and
    those that hold one; any other name is not found, as if nothing had it. Only owners manage
    catalogs. Who may write a catalog or namespace creates and deletes the namespaces in it.
    """

    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        object_storage: ObjectStorage,
        run_outputs: RunOutputStorage,
        applier: AccessApplier,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.object_storage = object_storage
        self.run_outputs = run_outputs
        self.applier = applier
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[Catalog]:
        project = await self._project(project_id)
        result = await self.session.scalars(
            select(Catalog)
            .where(visible_to(reader(self.principal, project.id)))
            .order_by(Catalog.created_at, Catalog.id)
        )
        return result.all()

    async def writable(self, catalogs: Sequence[Catalog]) -> dict[uuid.UUID, Reach]:
        """What the caller may write of these catalogs of one project, by the catalog's id."""
        if not catalogs:
            return {}
        subject = reader(self.principal, catalogs[0].project_id)
        return await reaches_of(self.session, subject, Access.WRITE, catalogs)

    async def get(self, project_id: str, catalog_name: str, *, owner: bool = False) -> Catalog:
        return await find_catalog(
            self.session, self.principal, project_id, catalog_name, owner=owner
        )

    async def create(self, project_id: str, data: CatalogCreate) -> Catalog:
        project = await self._project(project_id, owner=True)
        if project.status != ProjectStatus.ACTIVE:
            raise ConflictError(f"Project '{project.display_name}' is not active")
        await _names(project.id).check_free(self.session, data.display_name)
        await self._check_sql_name_free(project, data.sql_name)
        catalog_id = uuid.uuid7()
        catalog = Catalog(
            id=catalog_id,
            project_id=project.id,
            display_name=data.display_name,
            sql_name=data.sql_name,
            description=data.description,
            bucket=bucket_name(catalog_id),
        )
        # The grant is there before the catalog is, so what the request left closed is never
        # open for a moment.
        if data.all_people_read:
            await new_grant(self.session, self.principal, catalog, Access.READ)
        self.session.add(catalog)
        # Saved as "provisioning" first, like projects: a crash leaves a row to retry.
        await commit_named(self.session)
        if data.all_people_read:
            log_given(self.principal, catalog, Access.READ)
        await self._provision(catalog)
        return catalog

    async def retry(self, project_id: str, catalog_name: str) -> Catalog:
        catalog = await self.get(project_id, catalog_name, owner=True)
        if catalog.status == CatalogStatus.ACTIVE:
            raise ConflictError(f"Catalog '{catalog_name}' is already active")
        catalog.status = CatalogStatus.PROVISIONING
        catalog.status_message = None
        await self.session.commit()
        await self._provision(catalog)
        return catalog

    async def update(self, project_id: str, catalog_name: str, data: CatalogUpdate) -> Catalog:
        # Never the name in SQL: queries and code use it.
        catalog = await self.get(project_id, catalog_name, owner=True)
        if data.display_name is not None:
            names = _names(catalog.project_id)
            await names.check_free(self.session, data.display_name, besides=catalog.id)
            catalog.display_name = data.display_name
        if data.description is not None:
            catalog.description = data.description
        await commit_named(self.session)
        return catalog

    async def delete(self, project_id: str, catalog_name: str, confirm_sql_name: str) -> None:
        if confirm_sql_name != catalog_name:
            raise InvalidRequestError("confirm_sql_name must match the catalog's name in SQL")
        catalog = await self.get(project_id, catalog_name, owner=True)
        await self.applier.lock()
        # Catalog server first: it refuses while namespaces or tables exist
        # (CatalogNotEmptyError, a 409), so no data is removed in that case.
        await self.catalog_server.delete_catalog(catalog.id)
        await self.object_storage.delete_bucket(catalog.bucket)
        # A script only loses its default. Locked, so that no target takes the catalog meanwhile.
        await self.session.execute(
            select(Catalog.id).where(Catalog.id == catalog.id).with_for_update()
        )
        await self.session.execute(
            update(Target)
            .where(Target.catalog_id == catalog.id, Target.kind == TargetKind.SCRIPT)
            .values(catalog_id=None, namespace=None)
        )
        # The other targets go with it, and the outputs of their runs. So do its grants.
        for target_id in await self.session.scalars(
            select(Target.id).where(Target.catalog_id == catalog.id)
        ):
            await self.run_outputs.delete_target(target_id)
        await self.session.delete(catalog)
        await self.session.commit()

    async def list_namespaces(
        self, project_id: str, catalog_name: str, parent: Namespace = ()
    ) -> Sequence[Namespace]:
        catalog, may_read = await self._readable(project_id, catalog_name)
        missing = _not_found("Namespace", catalog, parent)
        if parent and not may_read.shows(parent):
            raise missing
        try:
            found = await self.catalog_server.list_namespaces(catalog.id, parent)
        except CatalogObjectNotFoundError:
            raise missing from None
        return sorted(namespace for namespace in found if may_read.shows(namespace))

    async def create_namespace(
        self, project_id: str, catalog_name: str, namespace: Namespace
    ) -> None:
        parent = namespace[:-1]
        catalog = await self._writable(project_id, catalog_name, parent, asked=parent)
        # Raises not found for a missing parent.
        siblings = await self.catalog_server.list_namespaces(catalog.id, namespace[:-1])
        if namespace in siblings:
            raise ConflictError(f"Namespace {'.'.join(namespace)} already exists")
        await self.catalog_server.create_namespace(catalog.id, namespace)
        await self.applier.commit_namespace(catalog, namespace)

    async def delete_namespace(
        self, project_id: str, catalog_name: str, namespace: Namespace
    ) -> None:
        parent = namespace[:-1]
        catalog = await self._writable(project_id, catalog_name, parent, asked=namespace)
        # Volumes live here, not on the catalog server, so it would not see them.
        if len(namespace) == 1:
            volume = await self.session.scalar(
                select(Volume.name)
                .where(
                    Volume.catalog_id == catalog.id,
                    func.lower(Volume.namespace) == namespace[0].lower(),
                )
                .limit(1)
            )
            if volume is not None:
                raise ConflictError(
                    f"Namespace {namespace[0]} still holds volumes. Delete them first."
                )
        await self.applier.lock()
        # Raises NamespaceNotEmptyError while tables or namespaces are inside.
        await self.catalog_server.drop_namespace(catalog.id, namespace)
        await self.applier.commit_dropped_namespace(catalog, namespace)

    async def list_tables(
        self, project_id: str, catalog_name: str, namespace: Namespace
    ) -> Sequence[str]:
        catalog, may_read = await self._readable(project_id, catalog_name)
        missing = _not_found("Namespace", catalog, namespace)
        if not may_read.shows(namespace):
            raise missing
        try:
            found = await self.catalog_server.list_tables(catalog.id, namespace)
        except CatalogObjectNotFoundError:
            raise missing from None
        return sorted(table for table in found if may_read.covers(namespace, table))

    async def describe_table(
        self, project_id: str, catalog_name: str, namespace: Namespace, name: str
    ) -> Table:
        catalog, may_read = await self._readable(project_id, catalog_name)
        missing = _not_found("Table", catalog, (*namespace, name))
        if not may_read.covers(namespace, name):
            raise missing
        try:
            return await self.catalog_server.load_table(catalog.id, namespace, name)
        except CatalogObjectNotFoundError:
            raise missing from None

    async def _readable(self, project_id: str, catalog_name: str) -> tuple[Catalog, Reach]:
        """The active catalog, and what the caller may read of it."""
        catalog = await self._active(project_id, catalog_name)
        subject = reader(self.principal, catalog.project_id)
        return catalog, await reach_of(self.session, subject, Access.READ, catalog)

    async def _writable(
        self, project_id: str, catalog_name: str, holder: Namespace, *, asked: Namespace
    ) -> Catalog:
        """The active catalog, if the caller may write all of `holder`: a namespace of it, or
        with an empty one the catalog. If not, `asked` is not found unless they may read
        something in it."""
        catalog, may_read = await self._readable(project_id, catalog_name)
        subject = reader(self.principal, catalog.project_id)
        may_write = await reach_of(self.session, subject, Access.WRITE, catalog)
        if may_write.covers(holder):
            return catalog
        if asked and not may_read.shows(asked):
            raise _not_found("Namespace", catalog, asked)
        kind = "namespace" if holder else "catalog"
        name = ".".join((catalog.sql_name, *holder))
        raise ForbiddenError(f"Only who may write {kind} '{name}' can do this")

    async def _active(self, project_id: str, catalog_name: str, *, owner: bool = False) -> Catalog:
        """The catalog, if it exists on the catalog server; its contents live there."""
        catalog = await self.get(project_id, catalog_name, owner=owner)
        if catalog.status != CatalogStatus.ACTIVE:
            raise ConflictError(f"Catalog '{catalog_name}' is not active")
        return catalog

    async def _project(self, project_id: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, project_id, owner=owner)

    async def _check_sql_name_free(self, project: Project, sql_name: str) -> None:
        other = await self.session.scalar(
            select(Catalog.display_name).where(
                Catalog.project_id == project.id, Catalog.sql_name == sql_name
            )
        )
        if other is not None:
            raise NameTakenError(
                f"Catalog '{other}' is already named {sql_name} in SQL: choose another name",
                field="sql_name",
            )

    async def _provision(self, catalog: Catalog) -> None:
        # Every step is idempotent, so a retry repeats them safely.
        try:
            await self.object_storage.create_bucket(catalog.bucket)
            await self.catalog_server.create_catalog(
                catalog.project_id, catalog.id, catalog.sql_name, catalog.bucket
            )
            await self.applier.lock()
            # Its grants say that they are applied only if they are.
            async with self.session.begin_nested():
                await self.applier.apply_catalog(catalog.project_id, catalog.id)
        except (ObjectStorageError, CatalogServerError) as exc:
            catalog.status = CatalogStatus.FAILED
            catalog.status_message = str(exc)
        else:
            catalog.status = CatalogStatus.ACTIVE
        await self.session.commit()
