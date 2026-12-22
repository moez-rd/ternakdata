from collections.abc import Mapping, Sequence
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.access import UsableAccounts, find_project, require_use, usable_accounts
from control_plane.auth.principal import Principal
from control_plane.code_sources.base import CodeSourceSettings
from control_plane.code_sources.registry import CODE_SOURCES
from control_plane.code_sources.workspace import WorkspaceSettings
from control_plane.errors import InvalidRequestError, NotFoundError
from control_plane.ids import new_id
from control_plane.names import commit_named
from control_plane.ports import RunOutputStorage
from control_plane.projects.models import Project
from control_plane.runs.models import Run
from control_plane.sealing import SecretBox
from control_plane.service_accounts.run_as import find_run_as
from control_plane.targets.execution import (
    check_starts_no_job,
    ensure_no_active_run,
    find_active_catalog,
    list_target_runs,
    target_names,
)
from control_plane.targets.models import Target, TargetKind
from control_plane.targets.registry import start_run
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation
from control_plane.transformations.schemas import TransformationCreate, TransformationUpdate
from control_plane.versions import service as versions
from control_plane.versions.models import TargetVersion, TargetVersionFile
from control_plane.workspaces.models import Workspace
from control_plane.workspaces.service import find_code_workspace


class TransformationService:
    """A project's transformations and starting their runs, as the caller (`principal`)
    may use them.

    Owners define transformations. Every member may see them and start runs with the default
    parameters. Others, and publishing code from a workspace, need use permission on the
    run-as account.
    """

    def __init__(
        self,
        session: AsyncSession,
        secret_box: SecretBox,
        run_outputs: RunOutputStorage,
        principal: Principal,
    ) -> None:
        self.session = session
        self.secret_box = secret_box
        self.run_outputs = run_outputs
        self.principal = principal

    async def list(self, project_id: str) -> Sequence[Transformation]:
        project = await self._project(project_id)
        result = await self.session.scalars(
            select(Transformation)
            .where(Transformation.project_id == project.id)
            .order_by(func.lower(Transformation.display_name))
        )
        return result.all()

    async def get(
        self, project_id: str, transformation_id: str, *, owner: bool = False
    ) -> Transformation:
        project = await self._project(project_id, owner=owner)
        transformation = await self.session.scalar(
            select(Transformation).where(
                Transformation.project_id == project.id,
                Transformation.short_id == transformation_id,
            )
        )
        if transformation is None:
            raise NotFoundError(
                f"Transformation '{transformation_id}' not found in project '{project_id}'"
            )
        return transformation

    async def usable_accounts(self, project_id: str) -> UsableAccounts:
        project = await self._project(project_id)
        return await usable_accounts(self.session, self.principal, project.id)

    async def create(self, project_id: str, data: TransformationCreate) -> Transformation:
        project = await self._project(project_id, owner=True)
        _check_code(data.kind, data.settings.model_dump(mode="json"), data.code)
        await self._check_catalogs(project, data.kind, data.settings.model_dump(mode="json"))
        names = target_names(project.id, TargetKind.TRANSFORMATION)
        await names.check_free(self.session, data.display_name)
        transformation = Transformation(
            # Known before the insert: the secret is sealed for this row.
            id=await new_id(self.session, Target),
            project_id=project.id,
            display_name=data.display_name,
            transformation_kind=data.kind,
            settings=data.settings.model_dump(mode="json"),
            code=_stored(data.code),
            workspace=await self._workspace(project, data.code),
            catalog=await find_active_catalog(self.session, project, data.catalog),
            namespace=data.namespace,
            run_as=await find_run_as(self.session, project, data.run_as_id),
        )
        if data.code_secret is not None:
            self._set_secret(
                transformation, transformation.code["kind"], data.code_secret.get_secret_value()
            )
        self.session.add(transformation)
        await commit_named(self.session)
        return transformation

    async def update(
        self, project_id: str, transformation_id: str, data: TransformationUpdate
    ) -> Transformation:
        transformation = await self.get(project_id, transformation_id, owner=True)
        project = await self.session.get_one(Project, transformation.project_id)
        if data.display_name is not None:
            await target_names(project.id, transformation.kind).check_free(
                self.session, data.display_name, besides=transformation.id
            )
            transformation.display_name = data.display_name
        if data.settings is not None:
            kind = kind_of(transformation.transformation_kind)
            try:
                settings = kind.settings.model_validate(data.settings)
            except ValidationError as error:
                raise InvalidRequestError(f"Not valid {kind.title} settings: {error}") from None
            transformation.settings = settings.model_dump(mode="json")
            await self._check_catalogs(project, kind.kind, transformation.settings)
        if data.code is not None:
            if not data.code.keeps_secret(transformation.code_source()):
                # The secret was given for other code: never send it there.
                transformation.sealed_code_secret = None
            transformation.code = _stored(data.code)
            transformation.workspace = await self._workspace(project, data.code)
        if data.code_secret is not None:
            self._set_secret(
                transformation, transformation.code["kind"], data.code_secret.get_secret_value()
            )
        if data.settings is not None or data.code is not None:
            _check_code(
                transformation.transformation_kind,
                transformation.settings,
                transformation.code_source(),
            )
        if data.catalog is not None:
            transformation.catalog = await find_active_catalog(self.session, project, data.catalog)
        if data.namespace is not None:
            transformation.namespace = data.namespace
        if data.run_as_id is not None:
            transformation.run_as = await find_run_as(self.session, project, data.run_as_id)
        transformation.updated_at = func.now()
        await commit_named(self.session)
        return transformation

    async def delete(self, project_id: str, transformation_id: str) -> None:
        transformation = await self.get(project_id, transformation_id, owner=True)
        await ensure_no_active_run(self.session, transformation)
        await check_starts_no_job(self.session, transformation)
        # Storage first: if it fails, the row stays and the delete can be repeated.
        await self.run_outputs.delete_target(transformation.id)
        await self.session.delete(transformation)
        await self.session.commit()

    async def start_run(
        self, project_id: str, transformation_id: str, parameters: Mapping[str, Any] | None = None
    ) -> Run:
        """Queues a run, with `parameters` as the transformation's kind takes them. The
        orchestrator starts it once the transformation's previous run has ended; its status
        tells how it goes."""
        transformation = await self.get(project_id, transformation_id)
        if transformation.workspace_code() is not None:
            await versions.check_runnable(self.session, transformation)
        return await start_run(self.session, transformation, parameters, principal=self.principal)

    async def list_runs(self, project_id: str, transformation_id: str, limit: int) -> Sequence[Run]:
        """The latest runs first."""
        transformation = await self.get(project_id, transformation_id)
        return await list_target_runs(self.session, transformation.id, limit)

    async def publish(self, project_id: str, transformation_id: str) -> TargetVersion:
        """Publishes the code's workspace folder as the next version, which runs run from
        then on."""
        transformation = await self.get(project_id, transformation_id)
        await require_use(
            self.session, self.principal, transformation.run_as, f"publish {transformation.label}"
        )
        return await versions.publish(self.session, transformation, self.principal.user_id)

    async def changes(self, project_id: str, transformation_id: str) -> versions.Changes:
        """What publishing now would change."""
        transformation = await self.get(project_id, transformation_id)
        return await versions.changes(self.session, transformation)

    async def list_versions(
        self, project_id: str, transformation_id: str
    ) -> Sequence[TargetVersion]:
        """The latest first."""
        transformation = await self.get(project_id, transformation_id)
        return await versions.list_versions(self.session, transformation)

    async def get_version(
        self, project_id: str, transformation_id: str, number: int
    ) -> tuple[TargetVersion, Sequence[TargetVersionFile]]:
        transformation = await self.get(project_id, transformation_id)
        return await versions.get_version(self.session, transformation, number)

    def _set_secret(self, transformation: Transformation, source: str, secret: str) -> None:
        """Seals the secret for the row; an empty one removes it."""
        if secret and CODE_SOURCES[source].secret is None:
            raise InvalidRequestError(f"Code from a {source} takes no secret")
        transformation.sealed_code_secret = (
            self.secret_box.seal({"secret": secret}, transformation.id.bytes) if secret else None
        )

    async def _workspace(self, project: Project, code: CodeSourceSettings) -> Workspace | None:
        """The workspace the code is in, for code from one."""
        if not isinstance(code, WorkspaceSettings):
            return None
        return await find_code_workspace(self.session, project, code.workspace_id)

    async def _check_catalogs(
        self, project: Project, kind_name: str, settings: dict[str, Any]
    ) -> None:
        """Refuses settings that name a catalog the project has not, or not active."""
        kind = kind_of(kind_name)
        asked = kind.catalogs(kind.settings.model_validate(settings))
        for transformation_id in sorted(asked.reads | asked.writes) if asked is not None else []:
            await find_active_catalog(self.session, project, transformation_id)

    async def _project(self, project_id: str, *, owner: bool = False) -> Project:
        return await find_project(self.session, self.principal, project_id, owner=owner)


def _stored(code: CodeSourceSettings) -> dict[str, Any]:
    """The code as transformations.code keeps it: without the workspace, which
    targets.workspace_id keeps."""
    return code.model_dump(mode="json", exclude={"workspace_id"})


def _check_code(kind_name: str, settings: dict[str, Any], code: CodeSourceSettings) -> None:
    """Refuses a workspace main file the kind cannot run."""
    if not isinstance(code, WorkspaceSettings):
        return
    kind = kind_of(kind_name)
    problem = kind.check_main(kind.settings.model_validate(settings), code.main)
    if problem is not None:
        raise InvalidRequestError(problem)
