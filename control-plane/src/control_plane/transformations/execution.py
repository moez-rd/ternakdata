"""Execution of a transformation: parameter checks and runner spec assembly."""

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.issuer.subjects import Access
from control_plane.sealing import SecretBox
from control_plane.targets.execution import (
    Internet,
    RunCannotStart,
    RunContext,
    RunnerSpec,
    invalid_parameters,
)
from control_plane.transformations.code_sources.registry import CODE_SOURCES, code_settings
from control_plane.transformations.kinds.base import SpecParts
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation
from control_plane.transformations.versions import no_version, published_code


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
        f"The {label.lower()} of transformation '{transformation.slug}'",
    )
    return secrets["secret"]


class TransformationExecutor:
    """Validates transformation run parameters and builds its kind's runner spec."""

    def validate_parameters(
        self, target: Transformation, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        kind = kind_of(target.transformation_kind)
        try:
            return kind.run_request.model_validate(dict(parameters)).model_dump()
        except ValidationError as error:
            raise invalid_parameters(target, error) from None

    async def build_spec(self, target: Transformation, context: RunContext) -> RunnerSpec:
        """Records on the run the version it runs, for published code: commit after."""
        context.require_active(target.catalog)
        secret = _code_secret_of(target, context.secret_box)
        code = code_settings(target.code)
        published = None
        if code.published:
            published = await published_code(context.session, target, context.run)
            if published is None:
                raise RunCannotStart(no_version(target))
        # Every active catalog of the project: models may read sources from any of them.
        catalogs = (
            await context.session.scalars(
                select(Catalog)
                .where(
                    Catalog.project_id == target.project_id,
                    Catalog.status == CatalogStatus.ACTIVE,
                )
                .order_by(Catalog.slug)
            )
        ).all()
        kind = kind_of(target.transformation_kind)
        parts = SpecParts(
            name=target.runner_name,
            code=code.runner_spec(secret, published),
            spark={
                "catalogs": [
                    {
                        "name": catalog.slug,
                        "uri": context.environment.catalog_uri,
                        # Lakekeeper finds a warehouse by its project and name.
                        "warehouse": f"{catalog.project_id}/{catalog.slug}",
                        "auth": context.catalog_auth(
                            catalog,
                            Access.WRITER if catalog.id == target.catalog_id else Access.READER,
                        ),
                    }
                    for catalog in catalogs
                ],
                "volume_signer_uri": context.environment.volume_signer_uri,
                "default_catalog": target.catalog.slug,
                "default_namespace": target.namespace,
            },
        )
        spec = kind.spec(
            parts,
            kind.settings.model_validate(target.settings),
            kind.run_request.model_validate(context.run.parameters),
        )
        return RunnerSpec(
            runner=kind.runner,
            internet=Internet.FETCH,
            spec=spec,
            environment=published.environment if published else None,
        )


TRANSFORMATION_EXECUTOR = TransformationExecutor()
