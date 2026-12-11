from typing import Any, assert_never

from control_plane.ingestions.models import Ingestion
from control_plane.ports import Login, PostgresLogin, RestApiLogin
from control_plane.runs.environment import RunEnvironment


def ingestion_spec(
    ingestion: Ingestion,
    login: Login,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any] | None,
) -> dict[str, Any]:
    """The ingest runner's RunSpec (runners/ingest/src/ingest_runner/spec.py) for one run.
    Holds secrets."""
    catalog = ingestion.catalog
    return {
        "ingestion": ingestion.runner_name,
        "source": _source(ingestion, login, environment),
        "target": {
            "catalog_uri": environment.catalog_uri,
            # Lakekeeper finds a warehouse by its project and name.
            "warehouse": f"{catalog.project_id}/{catalog.slug}",
            "namespace": ingestion.namespace,
            "bucket": catalog.bucket,
            "auth": catalog_auth,
        },
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": environment.storage_access_key,
            "secret_key": environment.storage_secret_key,
        },
    }


def _source(ingestion: Ingestion, login: Login, environment: RunEnvironment) -> dict[str, Any]:
    match login:
        case PostgresLogin():
            return {
                "kind": "postgres",
                "host": login.host,
                "port": login.port,
                "database": login.database,
                "user": login.user,
                "password": login.password,
                "sslmode": login.sslmode,
                "db_schema": ingestion.source["db_schema"],
                "tables": ingestion.source["tables"],
            }
        case RestApiLogin():
            return {
                "kind": "rest_api",
                "base_url": login.base_url,
                "auth": login.auth.model_dump(),
                "secret": login.secret,
                "headers": dict(login.headers),
                "allow_private": environment.allow_private_sources,
                "resources": ingestion.source["resources"],
            }
        case _:
            assert_never(login)
