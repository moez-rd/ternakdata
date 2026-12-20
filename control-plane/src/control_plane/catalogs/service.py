import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus, bucket_name
from control_plane.catalogs.schemas import CatalogCreate, CatalogUpdate
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.issuer.subjects import Access, catalog_subject
from control_plane.ports import (
    CatalogServer,
    CatalogServerError,
    Namespace,
    ObjectStorage,
    ObjectStorageError,
    RunOutputStorage,
    Table,
)
from control_plane.projects.models import Project, ProjectStatus
from control_plane.targets.models import Target
from control_plane.volumes.models import Volume


async def find_catalog(
    session: AsyncSession,
    principal: Principal,
    project_slug: str,
    slug: str,
    *,
    owner: bool = False,
) -> Catalog:
    project = await find_project(session, principal, project_slug, owner=owner)
    catalog = await session.scalar(
        select(Catalog).where(Catalog.project_id == project.id, Catalog.slug == slug)
    )
    if catalog is None:
        raise NotFoundError(f"Catalog '{slug}' not found in project '{project_slug}'")
    return catalog


async def grant_catalog(catalog_server: CatalogServer, catalog_id: uuid.UUID) -> None:
    """Lets the catalog's reader and writer subjects (run tokens, query sessions) use it."""
    await catalog_server.grant_catalog(
        catalog_id,
        reader=catalog_subject(catalog_id, Access.READER),
        writer=catalog_subject(catalog_id, Access.WRITER),
    )


class CatalogService:
    """Catalogs, as the caller (`principal`) may see and change them.

    Every member of a project works with all of its catalogs; only owners manage them.
    """

    def __init__(
        self,
        session: AsyncSession,
        catalog_server: CatalogServer,
        object_storage: ObjectStorage,
        run_outputs: RunOutputStorage,
        principal: Principal,
    ) -> None:
        self.session = session
        self.catalog_server = catalog_server
        self.object_storage = object_storage
        self.run_outputs = run_outputs
        self.principal = principal

    async def list(self, project_slug: str) -> Sequence[Catalog]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Catalog)
            .where(Catalog.project_id == project.id)
            .order_by(Catalog.created_at, Catalog.id)
        )
        return result.all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Catalog:
        return await find_catalog(self.session, self.principal, project_slug, slug, owner=owner)

    async def create(self, project_slug: str, data: CatalogCreate) -> Catalog:
        project = await self._project(project_slug, owner=True)
        if project.status != ProjectStatus.ACTIVE:
            raise ConflictError(f"Project '{project_slug}' is not active")
        catalog_id = uuid.uuid7()
        catalog = Catalog(
            id=catalog_id,
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            description=data.description,
            bucket=bucket_name(catalog_id),
        )
        self.session.add(catalog)
        try:
            # Saved as "provisioning" first, like projects: a crash leaves a row to retry.
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        await self._provision(catalog)
        return catalog

    async def retry(self, project_slug: str, slug: str) -> Catalog:
        catalog = await self.get(project_slug, slug, owner=True)
        if catalog.status == CatalogStatus.ACTIVE:
            raise ConflictError(f"Catalog '{slug}' is already active")
        catalog.status = CatalogStatus.PROVISIONING
        catalog.status_message = None
        await self.session.commit()
        await self._provision(catalog)
        return catalog

    async def update(self, project_slug: str, slug: str, data: CatalogUpdate) -> Catalog:
        # Never the slug: it is the catalog name in SQL.
        catalog = await self.get(project_slug, slug, owner=True)
        if data.display_name is not None:
            catalog.display_name = data.display_name
        if data.description is not None:
            catalog.description = data.description
        await self.session.commit()
        return catalog

    async def delete(self, project_slug: str, slug: str, confirm_slug: str) -> None:
        if confirm_slug != slug:
            raise InvalidRequestError("confirm_slug must match the catalog slug")
        catalog = await self.get(project_slug, slug, owner=True)
        # Catalog server first: it refuses while namespaces or tables exist
        # (CatalogNotEmptyError, a 409), so no data is removed in that case.
        await self.catalog_server.delete_catalog(catalog.id)
        await self.object_storage.delete_bucket(catalog.bucket)
        # Its targets go with it, and the outputs of their runs.
        for target_id in await self.session.scalars(
            select(Target.id).where(Target.catalog_id == catalog.id)
        ):
            await self.run_outputs.delete_target(target_id)
        await self.session.delete(catalog)
        await self.session.commit()

    async def list_namespaces(
        self, project_slug: str, slug: str, parent: Namespace = ()
    ) -> Sequence[Namespace]:
        catalog = await self._active(project_slug, slug)
        return sorted(await self.catalog_server.list_namespaces(catalog.id, parent))

    async def create_namespace(self, project_slug: str, slug: str, namespace: Namespace) -> None:
        catalog = await self._active(project_slug, slug, owner=True)
        # Raises not found for a missing parent; the catalog server itself would create it.
        siblings = await self.catalog_server.list_namespaces(catalog.id, namespace[:-1])
        if namespace in siblings:
            raise ConflictError(f"Namespace {'.'.join(namespace)} already exists")
        await self.catalog_server.create_namespace(catalog.id, namespace)

    async def delete_namespace(self, project_slug: str, slug: str, namespace: Namespace) -> None:
        catalog = await self._active(project_slug, slug, owner=True)
        # Volumes live here, not on the catalog server, so it would not see them.
        if len(namespace) == 1:
            volume = await self.session.scalar(
                select(Volume.name)
                .where(Volume.catalog_id == catalog.id, Volume.namespace == namespace[0])
                .limit(1)
            )
            if volume is not None:
                raise ConflictError(
                    f"Namespace {namespace[0]} still holds volumes. Delete them first."
                )
        # Raises NamespaceNotEmptyError while tables or namespaces are inside.
        await self.catalog_server.drop_namespace(catalog.id, namespace)

    async def list_tables(
        self, project_slug: str, slug: str, namespace: Namespace
    ) -> Sequence[str]:
        catalog = await self._active(project_slug, slug)
        return sorted(await self.catalog_server.list_tables(catalog.id, namespace))

    async def describe_table(
        self, project_slug: str, slug: str, namespace: Namespace, name: str
    ) -> Table:
        catalog = await self._active(project_slug, slug)
        return await self.catalog_server.load_table(catalog.id, namespace, name)

    async def _active(self, project_slug: str, slug: str, *, owner: bool = False) -> Catalog:
        """The catalog, if it exists on the catalog server; its contents live there."""
        catalog = await self.get(project_slug, slug, owner=owner)
        if catalog.status != CatalogStatus.ACTIVE:
            raise ConflictError(f"Catalog '{slug}' is not active")
        return catalog

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)

    async def _provision(self, catalog: Catalog) -> None:
        # Every step is idempotent, so a retry repeats them safely.
        try:
            await self.object_storage.create_bucket(catalog.bucket)
            await self.catalog_server.create_catalog(
                catalog.project_id, catalog.id, catalog.slug, catalog.bucket
            )
            await grant_catalog(self.catalog_server, catalog.id)
        except (ObjectStorageError, CatalogServerError) as exc:
            catalog.status = CatalogStatus.FAILED
            catalog.status_message = str(exc)
        else:
            catalog.status = CatalogStatus.ACTIVE
        await self.session.commit()
