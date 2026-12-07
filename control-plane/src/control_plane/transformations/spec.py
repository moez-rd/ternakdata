from collections.abc import Sequence
from typing import Any

from control_plane.catalogs.models import Catalog
from control_plane.runs.environment import RunEnvironment
from control_plane.transformations.models import Transformation


def transformation_spec(
    transformation: Transformation,
    catalogs: Sequence[Catalog],
    git_token: str | None,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any] | None,
) -> dict[str, Any]:
    """The dbt runner's RunSpec (runners/dbt/src/dbt_runner/spec.py) for one run, with
    `catalogs` for Spark: the transformation's own and those it may read from. Holds
    secrets. The command and selection, the run's own, are added by runs.specs."""
    return {
        "transformation": transformation.runner_name,
        "git": {
            "url": transformation.repository_url,
            "ref": transformation.ref,
            "subdirectory": transformation.subdirectory,
            "username": transformation.git_username,
            "token": git_token,
        },
        "spark": {
            "remote": environment.spark_remote,
            "catalogs": [
                {
                    "name": catalog.slug,
                    "uri": environment.spark_catalog_uri,
                    # Lakekeeper finds a warehouse by its project and name.
                    "warehouse": f"{catalog.project_id}/{catalog.slug}",
                    "auth": catalog_auth,
                }
                for catalog in catalogs
            ],
            "default_catalog": transformation.catalog.slug,
            "default_namespace": transformation.namespace,
        },
    }
