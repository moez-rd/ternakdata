import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.jobs.service import check_starts_no_job
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import ACTIVE_STATUSES, Run, RunLog
from control_plane.runs.schemas import TransformationRunRequest
from control_plane.sealing import SecretBox
from control_plane.transformations.models import Transformation
from control_plane.transformations.schemas import TransformationCreate, TransformationUpdate


class TransformationService:
    """A project's transformations and their runs, as the caller (`principal`) may use them.

    Owners define transformations. Every member may see them, and start and stop runs: a
    run only builds what the repository's ref holds, where its owner chose.
    """

    def __init__(
        self,
        session: AsyncSession,
        secret_box: SecretBox,
        principal: Principal,
        *,
        allow_local_repositories: bool = False,
    ) -> None:
        self.session = session
        self.secret_box = secret_box
        self.principal = principal
        # file:// URLs clone from the control plane's own disk: for development only.
        self.allow_local_repositories = allow_local_repositories

    async def list(self, project_slug: str) -> Sequence[Transformation]:
        project = await self._project(project_slug)
        result = await self.session.scalars(
            select(Transformation)
            .where(Transformation.project_id == project.id)
            .order_by(Transformation.slug)
        )
        return result.all()

    async def get(self, project_slug: str, slug: str, *, owner: bool = False) -> Transformation:
        project = await self._project(project_slug, owner=owner)
        transformation = await self.session.scalar(
            select(Transformation).where(
                Transformation.project_id == project.id, Transformation.slug == slug
            )
        )
        if transformation is None:
            raise NotFoundError(f"Transformation '{slug}' not found in project '{project_slug}'")
        return transformation

    async def create(self, project_slug: str, data: TransformationCreate) -> Transformation:
        project = await self._project(project_slug, owner=True)
        self._check_url(data.repository_url)
        transformation = Transformation(
            # Known before the insert: the token is sealed for this row.
            id=uuid.uuid7(),
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            repository_url=data.repository_url,
            ref=data.ref,
            subdirectory=data.subdirectory,
            git_username=data.git_username or None,
            catalog=await self._catalog(project, data.catalog),
            namespace=data.namespace,
        )
        if data.git_token is not None:
            self._set_token(transformation, data.git_token.get_secret_value())
        self.session.add(transformation)
        try:
            await self.session.commit()
        except IntegrityError:
            await self.session.rollback()
            raise ConflictError(
                f"Slug '{data.slug}' is already taken in project '{project_slug}'"
            ) from None
        return transformation

    async def update(
        self, project_slug: str, slug: str, data: TransformationUpdate
    ) -> Transformation:
        transformation = await self.get(project_slug, slug, owner=True)
        project = await self.session.get_one(Project, transformation.project_id)
        if data.display_name is not None:
            transformation.display_name = data.display_name
        if data.repository_url is not None and data.repository_url != transformation.repository_url:
            self._check_url(data.repository_url)
            transformation.repository_url = data.repository_url
            # The token was given for the old repository: never send it elsewhere.
            transformation.sealed_git_token = None
        if data.ref is not None:
            transformation.ref = data.ref
        if data.subdirectory is not None:
            transformation.subdirectory = data.subdirectory
        if data.git_username is not None:
            transformation.git_username = data.git_username or None
        if data.git_token is not None:
            self._set_token(transformation, data.git_token.get_secret_value())
        if data.catalog is not None:
            transformation.catalog = await self._catalog(project, data.catalog)
        if data.namespace is not None:
            transformation.namespace = data.namespace
        await self.session.commit()
        return transformation

    async def delete(self, project_slug: str, slug: str) -> None:
        transformation = await self.get(project_slug, slug, owner=True)
        active = await self.session.scalar(
            select(Run).where(
                Run.transformation_id == transformation.id, Run.status.in_(ACTIVE_STATUSES)
            )
        )
        if active is not None:
            raise ConflictError(
                f"Transformation '{slug}' has a run in progress: wait for it to end"
            )
        await check_starts_no_job(self.session, transformation)
        await self.session.delete(transformation)
        await self.session.commit()

    async def start_run(
        self, project_slug: str, slug: str, request: TransformationRunRequest
    ) -> Run:
        """Queues a run. The orchestrator starts it once the transformation's previous run
        has ended; its status tells how it goes."""
        transformation = await self.get(project_slug, slug)
        run = Run(transformation_id=transformation.id, parameters=request.model_dump())
        return await queue.enqueue(
            self.session,
            run,
            already_queued=f"Transformation '{slug}' already has a run waiting",
        )

    async def cancel_run(self, project_slug: str, slug: str, run_id: uuid.UUID) -> Run:
        """Cancels a queued run, or asks a running one to stop."""
        return await queue.cancel(self.session, await self.get_run(project_slug, slug, run_id))

    async def run_logs(
        self, project_slug: str, slug: str, run_id: uuid.UUID, *, after: int, limit: int
    ) -> Sequence[RunLog]:
        run = await self.get_run(project_slug, slug, run_id)
        return await queue.logs(self.session, run, after=after, limit=limit)

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        transformation = await self.get(project_slug, slug)
        result = await self.session.scalars(
            select(Run)
            .where(Run.transformation_id == transformation.id)
            .order_by(Run.created_at.desc(), Run.id.desc())
            .limit(limit)
        )
        return result.all()

    async def get_run(self, project_slug: str, slug: str, run_id: uuid.UUID) -> Run:
        transformation = await self.get(project_slug, slug)
        run = await self.session.scalar(
            select(Run).where(Run.id == run_id, Run.transformation_id == transformation.id)
        )
        if run is None:
            raise NotFoundError(f"Run {run_id} not found in transformation '{slug}'")
        return run

    def _set_token(self, transformation: Transformation, token: str) -> None:
        """Seals the token for the row; an empty one removes it."""
        transformation.sealed_git_token = (
            self.secret_box.seal({"token": token}, transformation.id.bytes) if token else None
        )

    def _check_url(self, url: str) -> None:
        if url.startswith("file://") and not self.allow_local_repositories:
            raise InvalidRequestError(
                "Local repositories (file://) are not allowed here: use an https:// URL"
            )

    async def _catalog(self, project: Project, slug: str) -> Catalog:
        catalog = await self.session.scalar(
            select(Catalog).where(Catalog.project_id == project.id, Catalog.slug == slug)
        )
        if catalog is None:
            raise InvalidRequestError(f"Project '{project.slug}' has no catalog '{slug}'")
        if catalog.status != CatalogStatus.ACTIVE:
            raise InvalidRequestError(f"Catalog '{slug}' is not active")
        return catalog

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def git_token_of(transformation: Transformation, secret_box: SecretBox) -> str | None:
    """The decrypted Git access token, or None when none is saved.

    Raises UnreadableSecretError when a saved token cannot be decrypted.
    """
    if transformation.sealed_git_token is None:
        return None
    secrets = secret_box.open_for(
        transformation.sealed_git_token,
        transformation.id.bytes,
        f"The access token of transformation '{transformation.slug}'",
    )
    return secrets["token"]
