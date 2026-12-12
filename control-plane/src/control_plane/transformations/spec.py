from collections.abc import Callable, Sequence
from typing import Any

from control_plane.catalogs.models import Catalog
from control_plane.issuer.subjects import Access
from control_plane.runs.environment import RunEnvironment
from control_plane.transformations.code_sources.registry import code_settings
from control_plane.transformations.kinds.base import SpecParts
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation


def transformation_spec(
    transformation: Transformation,
    catalogs: Sequence[Catalog],
    code_secret: str | None,
    environment: RunEnvironment,
    catalog_auth: Callable[[Catalog, Access], dict[str, Any]],
    parameters: dict[str, Any],
) -> dict[str, Any]:
    """The spec of the transformation's runner for one run, as its kind builds it, with
    `catalogs` for Spark: the transformation's own, which it writes, and those it reads
    from, each with its `catalog_auth`; and the run's `parameters`. Holds secrets."""
    kind = kind_of(transformation.transformation_kind)
    parts = SpecParts(
        name=transformation.runner_name,
        code=code_settings(transformation.code).runner_spec(code_secret),
        spark={
            "remote": environment.spark_remote,
            "catalogs": [
                {
                    "name": catalog.slug,
                    "uri": environment.catalog_uri,
                    # Lakekeeper finds a warehouse by its project and name.
                    "warehouse": f"{catalog.project_id}/{catalog.slug}",
                    "auth": catalog_auth(
                        catalog,
                        Access.WRITER if catalog.id == transformation.catalog_id else Access.READER,
                    ),
                }
                for catalog in catalogs
            ],
            "default_catalog": transformation.catalog.slug,
            "default_namespace": transformation.namespace,
        },
    )
    return kind.spec(
        parts,
        kind.settings.model_validate(transformation.settings),
        kind.run_request.model_validate(parameters),
    )
