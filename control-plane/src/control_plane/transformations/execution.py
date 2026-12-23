"""Execution of a transformation: parameter checks and runner spec assembly."""

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from control_plane.code_sources.registry import CODE_SOURCES
from control_plane.errors import InvalidRequestError
from control_plane.grants.missing import Need
from control_plane.issuer.subjects import Access
from control_plane.sealing import SecretBox
from control_plane.targets.execution import (
    Internet,
    RunCannotStart,
    RunContext,
    RunnerSpec,
    invalid_parameters,
)
from control_plane.transformations.kinds.base import SpecParts
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation
from control_plane.versions.service import no_version, published_code


def _code_secret_of(transformation: Transformation, secret_box: SecretBox) -> str | None:
    """The decrypted secret of the code source, or None when none is saved.

    Raises UnreadableSecretError when a saved secret cannot be decrypted.
    """
    secret = CODE_SOURCES[transformation.code["kind"]].secret
    if transformation.sealed_code_secret is None or secret is None:
        return None
    label = secret.label
    secrets = secret_box.open_for(
        transformation.sealed_code_secret,
        transformation.id.bytes,
        f"The {label.lower()} of transformation '{transformation.display_name}'",
    )
    return secrets["secret"]


def needs_of(transformation: Transformation) -> list[Need]:
    """The access its run-as account needs, as build_spec checks it when a run starts. What else
    its code reads and writes is only known while it runs."""
    return [Need(Access.WRITE, transformation.catalog, (transformation.namespace,))]


class TransformationExecutor:
    """Validates transformation run parameters and builds its kind's runner spec."""

    def validate_parameters(
        self, target: Transformation, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        kind = kind_of(target.transformation_kind)
        settings = kind.settings.model_validate(target.settings)
        try:
            request = kind.run_request.model_validate(dict(parameters))
            return kind.check_request(settings, request).model_dump()
        except ValidationError as error:
            raise invalid_parameters(target, error) from None
        except ValueError as error:
            raise InvalidRequestError(f"Not valid parameters for {target.label}: {error}") from None

    async def build_spec(self, target: Transformation, context: RunContext) -> RunnerSpec:
        """Records on the run the version it runs, for published code, and the file: commit
        after."""
        context.require_active(target.catalog)
        # Its code may name other namespaces: those are only known while it runs.
        await context.require_write(target.catalog, target.namespace)
        secret = _code_secret_of(target, context.secret_box)
        code = target.code_source()
        published = None
        if code.published:
            published = await published_code(context.session, target, context.run)
            if published is None:
                raise RunCannotStart(no_version(target))
        kind = kind_of(target.transformation_kind)
        settings = kind.settings.model_validate(target.settings)
        run = context.run
        if kind.main is not None:
            # The version's, not the settings': they may name another since it was published.
            # Asked again for the spec, code from Git keeps the file the run started with.
            run.main_file = published.main if published else run.main_file or kind.main(settings)
        try:
            request = kind.check_request(settings, kind.run_request.model_validate(run.parameters))
        except ValueError as error:
            raise RunCannotStart(f"Not valid parameters: {error}") from None
        catalogs = await context.active_catalogs()
        parts = SpecParts(
            name=target.runner_name,
            code=code.runner_spec(secret, published),
            auth=await context.auth(),
            spark={
                "catalogs": [
                    {
                        "name": catalog.sql_name,
                        "uri": context.environment.catalog_uri,
                        # Lakekeeper finds a warehouse by its project and name.
                        "warehouse": f"{catalog.project_id}/{catalog.sql_name}",
                    }
                    for catalog in catalogs
                ],
                "volume_signer_uri": context.environment.volume_signer_uri,
                "default_catalog": target.catalog.sql_name,
                "default_namespace": target.namespace,
            },
            main=run.main_file,
            output_uri=context.environment.run_output_uri if run.keeps_output else None,
        )
        spec = kind.spec(parts, settings, request)
        return RunnerSpec(
            runner=kind.runner,
            internet=Internet.FETCH,
            spec=spec,
            environment=published.environment if published else None,
        )


TRANSFORMATION_EXECUTOR = TransformationExecutor()
