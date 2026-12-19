"""Execution of an ingestion: parameter checks, job compatibility, and dlt runner spec."""

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from control_plane.connections.service import secret_of
from control_plane.errors import InvalidRequestError
from control_plane.ingestions.models import Ingestion
from control_plane.issuer.subjects import Access
from control_plane.ports import StorageKeys
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.schemas import IngestionRunRequest
from control_plane.targets.execution import (
    Internet,
    RunCannotStart,
    RunContext,
    RunnerSpec,
    invalid_parameters,
)
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import logical_path, object_key


def missing_tables(ingestion: Ingestion, parameters: Mapping[str, Any]) -> list[str]:
    """Tables selected by `parameters` that are not present in `ingestion`."""
    selected = parameters.get("tables")
    if not selected:
        return []
    return sorted(set(selected) - set(ingestion.table_names))


class IngestionExecutor:
    """Validates ingestion run parameters and builds the complete dlt runner spec."""

    def validate_parameters(
        self, target: Ingestion, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        try:
            request = IngestionRunRequest.model_validate(dict(parameters))
        except ValidationError as error:
            raise invalid_parameters(target, error) from None
        if request.tables is not None:
            unknown = missing_tables(target, {"tables": request.tables})
            if unknown:
                raise InvalidRequestError(f"{target.label} has no table {', '.join(unknown)}")
        return request.model_dump(exclude_none=True)

    async def build_spec(self, target: Ingestion, context: RunContext) -> RunnerSpec:
        context.require_active(target.catalog)
        connection = target.connection
        secret = secret_of(connection, context.secret_box) if connection is not None else None
        catalog_auth = context.catalog_auth(target.catalog, Access.WRITER)
        source_volume = None
        if target.source_volume is not None:
            read = target.source_volume.catalog
            context.require_active(read)
            source_volume = _volume_source(
                target.source_volume,
                context.environment,
                context.catalog_auth(read, Access.READER),
            )
        if target.volume is not None:
            destination = _volume_target(target, context.environment, catalog_auth)
        else:
            # dlt keeps everything of the ingestion, its tables too, under <bucket>/<namespace>/.
            keys = await context.storage_keys(target.catalog, target.namespace)
            destination = _table_target(target, context.environment, catalog_auth, keys)

        request = IngestionRunRequest.model_validate(context.run.parameters)
        select: list[str] | None = None
        if request.tables is not None:
            # The ingestion may have changed since the run was queued.
            select = [name for name in target.table_names if name in request.tables]
            if not select:
                raise RunCannotStart("None of the tables asked for is in the ingestion any more")

        spec = {
            "ingestion": target.runner_name,
            "kind": target.source_kind,
            "settings": connection.settings if connection is not None else {},
            "secret": secret,
            "source": target.source,
            "source_volume": source_volume,
            "allow_private": context.environment.allow_private_sources,
            "target": destination,
            "full_refresh": request.full_refresh,
            "select": select,
        }
        return RunnerSpec(runner="dlt", internet=Internet.RUN, spec=spec)


def _volume_source(
    volume: Volume, environment: RunEnvironment, catalog_auth: dict[str, Any]
) -> dict[str, Any]:
    """The volume an ingestion reads files of. No storage key: the runner has each request
    signed by the volume signer with the reader `catalog_auth` of the volume's catalog."""
    catalog = volume.catalog
    return {
        "endpoint": environment.storage_endpoint,
        "region": environment.storage_region,
        "bucket": catalog.bucket,
        # Keys of its files start with it.
        "prefix": object_key(volume.id, ""),
        # The same as people name it, for _file_path and messages.
        "path": logical_path(catalog.slug, volume.namespace, volume.name, ""),
        "signer_uri": environment.volume_signer_uri,
        "auth": catalog_auth,
    }


def _table_target(
    ingestion: Ingestion,
    environment: RunEnvironment,
    catalog_auth: dict[str, Any],
    storage_keys: StorageKeys,
) -> dict[str, Any]:
    """Tables of the ingestion's namespace, with the catalog's `catalog_auth` and
    `storage_keys` limited to the namespace, for dlt's own files."""
    catalog = ingestion.catalog
    return {
        "kind": "tables",
        "catalog_uri": environment.catalog_uri,
        # Lakekeeper finds a warehouse by its project and name.
        "warehouse": f"{catalog.project_id}/{catalog.slug}",
        "namespace": ingestion.namespace,
        "bucket": catalog.bucket,
        "auth": catalog_auth,
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": storage_keys.access_key,
            "secret_key": storage_keys.secret_key,
            "session_token": storage_keys.session_token,
        },
    }


def _volume_target(
    ingestion: Ingestion, environment: RunEnvironment, catalog_auth: dict[str, Any]
) -> dict[str, Any]:
    """The ingestion's folder of its volume. No storage key: the runner has each request
    signed by the volume signer with the catalog's writer `catalog_auth`."""
    volume = ingestion.volume
    if volume is None:
        raise ValueError(f"{ingestion.label} writes tables, not files")
    catalog = ingestion.catalog
    return {
        "kind": "volume",
        "endpoint": environment.storage_endpoint,
        "region": environment.storage_region,
        "bucket": catalog.bucket,
        # Keys of the copies start with it; each item's files go in a folder of its name.
        "prefix": object_key(volume.id, ingestion.folder),
        # For logs and errors: where the files go, as people name it.
        "path": logical_path(catalog.slug, volume.namespace, volume.name, ingestion.folder),
        "signer_uri": environment.volume_signer_uri,
        "auth": catalog_auth,
    }


INGESTION_EXECUTOR = IngestionExecutor()
