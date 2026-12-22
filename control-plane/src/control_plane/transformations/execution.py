"""Execution of a transformation: parameter checks and runner spec assembly."""

from collections.abc import Collection, Mapping
from typing import Any

from pydantic import ValidationError

from control_plane.code_sources.registry import CODE_SOURCES
from control_plane.errors import InvalidRequestError
from control_plane.sealing import SecretBox
from control_plane.targets.execution import (
    Internet,
    RunCannotStart,
    RunContext,
    RunnerSpec,
    invalid_parameters,
)
from control_plane.transformations.kinds.base import Catalogs, SpecParts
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


def _named(asked: Catalogs | None, active: Collection[str]) -> set[str]:
    """The catalogs a run's spec names besides its own, by name in SQL: those its kind asks
    for, or every active one of the project. Raises RunCannotStart when one is not active."""
    if asked is None:
        return set(active)
    names = asked.reads | asked.writes
    if missing := sorted(names - set(active)):
        raise RunCannotStart(f"The project has no active catalog {', '.join(missing)}")
    return set(names)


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
        """Records on the run the version it runs, for published code: commit after."""
        context.require_active(target.catalog)
        secret = _code_secret_of(target, context.secret_box)
        code = target.code_source()
        published = None
        if code.published:
            published = await published_code(context.session, target, context.run)
            if published is None:
                raise RunCannotStart(no_version(target))
        kind = kind_of(target.transformation_kind)
        settings = kind.settings.model_validate(target.settings)
        try:
            request = kind.check_request(
                settings, kind.run_request.model_validate(context.run.parameters)
            )
        except ValueError as error:
            raise RunCannotStart(f"Not valid parameters: {error}") from None
        active = {catalog.sql_name: catalog for catalog in await context.active_catalogs()}
        named = _named(kind.catalogs(settings), active) | {target.catalog.sql_name}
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
                    for catalog in (active[name] for name in sorted(named))
                ],
                "volume_signer_uri": context.environment.volume_signer_uri,
                "default_catalog": target.catalog.sql_name,
                "default_namespace": target.namespace,
            },
            output_uri=context.environment.run_output_uri,
        )
        spec = kind.spec(parts, settings, request)
        return RunnerSpec(
            runner=kind.runner,
            internet=Internet.FETCH,
            spec=spec,
            environment=published.environment if published else None,
        )


TRANSFORMATION_EXECUTOR = TransformationExecutor()
