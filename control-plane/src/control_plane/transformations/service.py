import uuid
from collections.abc import Sequence
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import find_project
from control_plane.auth.principal import Principal
from control_plane.errors import ConflictError, InvalidRequestError, NotFoundError
from control_plane.projects.models import Project
from control_plane.runs import queue
from control_plane.runs.models import Run
from control_plane.sealing import SecretBox
from control_plane.targets.helpers import (
    check_starts_no_job,
    ensure_no_active_run,
    find_active_catalog,
    list_target_runs,
)
from control_plane.transformations.code_sources.registry import CODE_SOURCES, code_settings
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation
from control_plane.transformations.schemas import TransformationCreate, TransformationUpdate


class TransformationService:
    """A project's transformations and starting their runs, as the caller (`principal`)
    may use them.

    Owners define transformations. Every member may see them and start runs: a run only
    builds what the code source holds, where its owner chose.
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
        # Repositories on the control plane's own disk (file:// URLs): for development only.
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
        data.code.check(allow_local=self.allow_local_repositories)
        transformation = Transformation(
            # Known before the insert: the secret is sealed for this row.
            id=uuid.uuid7(),
            project_id=project.id,
            slug=data.slug,
            display_name=data.display_name,
            transformation_kind=data.kind,
            settings=data.settings.model_dump(mode="json"),
            code=data.code.model_dump(mode="json"),
            catalog=await find_active_catalog(self.session, project, data.catalog),
            namespace=data.namespace,
        )
        if data.code_secret is not None:
            self._set_secret(transformation, data.code_secret.get_secret_value())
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
        if data.settings is not None:
            kind = kind_of(transformation.transformation_kind)
            try:
                settings = kind.settings.model_validate(data.settings)
            except ValidationError as error:
                raise InvalidRequestError(f"Not valid {kind.title} settings: {error}") from None
            transformation.settings = settings.model_dump(mode="json")
        if data.code is not None:
            data.code.check(allow_local=self.allow_local_repositories)
            if not data.code.keeps_secret(code_settings(transformation.code)):
                # The secret was given for other code: never send it there.
                transformation.sealed_code_secret = None
            transformation.code = data.code.model_dump(mode="json")
        if data.code_secret is not None:
            self._set_secret(transformation, data.code_secret.get_secret_value())
        if data.catalog is not None:
            transformation.catalog = await find_active_catalog(self.session, project, data.catalog)
        if data.namespace is not None:
            transformation.namespace = data.namespace
        transformation.updated_at = func.now()
        await self.session.commit()
        return transformation

    async def delete(self, project_slug: str, slug: str) -> None:
        transformation = await self.get(project_slug, slug, owner=True)
        await ensure_no_active_run(self.session, transformation)
        await check_starts_no_job(self.session, transformation)
        await self.session.delete(transformation)
        await self.session.commit()

    async def start_run(self, project_slug: str, slug: str, parameters: dict[str, Any]) -> Run:
        """Queues a run, with `parameters` as the transformation's kind takes them. The
        orchestrator starts it once the transformation's previous run has ended; its status
        tells how it goes."""
        transformation = await self.get(project_slug, slug)
        request = run_request(transformation, parameters)
        run = Run(target=transformation, parameters=request)
        return await queue.enqueue(
            self.session,
            run,
            already_queued=f"Transformation '{slug}' already has a run waiting",
        )

    async def list_runs(self, project_slug: str, slug: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        transformation = await self.get(project_slug, slug)
        return await list_target_runs(self.session, transformation.id, limit)

    def _set_secret(self, transformation: Transformation, secret: str) -> None:
        """Seals the secret for the row; an empty one removes it."""
        transformation.sealed_code_secret = (
            self.secret_box.seal({"secret": secret}, transformation.id.bytes) if secret else None
        )

    async def _project(self, slug: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, slug, owner=owner)


def run_request(transformation: Transformation, parameters: dict[str, Any]) -> dict[str, Any]:
    """The run's parameters, checked by the transformation's kind, with their defaults.

    Raises InvalidRequestError, saying what is wrong.
    """
    kind = kind_of(transformation.transformation_kind)
    try:
        return kind.run_request.model_validate(parameters).model_dump()
    except ValidationError as error:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in e['loc']) or 'parameters'}: {e['msg']}"
            for e in error.errors()
        )
        raise InvalidRequestError(
            f"Not valid parameters for {transformation.label}: {problems}"
        ) from None


def code_secret_of(transformation: Transformation, secret_box: SecretBox) -> str | None:
    """The decrypted secret of the code source, or None when none is saved.

    Raises UnreadableSecretError when a saved secret cannot be decrypted.
    """
    if transformation.sealed_code_secret is None:
        return None
    label = CODE_SOURCES[transformation.code["kind"]].secret.label
    secrets = secret_box.open_for(
        transformation.sealed_code_secret,
        transformation.id.bytes,
        f"The {label.lower()} of transformation '{transformation.slug}'",
    )
    return secrets["secret"]
