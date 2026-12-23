"""Execution of an ingestion: parameter checks, job compatibility, and dlt runner spec."""

from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from control_plane.connections.models import Connection
from control_plane.connections.service import secret_of
from control_plane.errors import InvalidRequestError
from control_plane.grants.missing import Need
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
from control_plane.versions.service import no_version, published_code
from control_plane.volumes.models import Volume
from control_plane.volumes.paths import logical_path, object_key
from ternakdata_connectors import python
from ternakdata_connectors.custom import CUSTOM
from ternakdata_connectors.custom.models import CustomSettings


def missing_tables(ingestion: Ingestion, parameters: Mapping[str, Any]) -> list[str]:
    """Tables selected by `parameters` that are not present in `ingestion`."""
    selected = parameters.get("tables")
    if not selected:
        return []
    return sorted(set(selected) - set(ingestion.table_names))


def needs_of(ingestion: Ingestion) -> list[Need]:
    """The access its run-as account needs, as build_spec checks it when a run starts."""
    needs = []
    if ingestion.source_volume is not None:
        needs.append(Need.of_volume(Access.READ, ingestion.source_volume))
    if ingestion.volume is not None:
        needs.append(Need.of_volume(Access.WRITE, ingestion.volume))
    else:
        needs.append(Need(Access.WRITE, ingestion.catalog, (ingestion.namespace,)))
    return needs


class IngestionExecutor:
    """Validates ingestion run parameters and builds the complete dlt runner spec."""

    def validate_parameters(
        self, target: Ingestion, parameters: Mapping[str, Any]
    ) -> dict[str, Any]:
        try:
            request = IngestionRunRequest.model_validate(dict(parameters))
        except ValidationError as error:
            raise invalid_parameters(target, error) from None
        if request.tables is not None and target.source_kind == python.KIND:
            raise InvalidRequestError(
                f"{target.label} loads every resource its code gives: it takes no tables"
            )
        if request.tables is not None:
            unknown = missing_tables(target, {"tables": request.tables})
            if unknown:
                raise InvalidRequestError(f"{target.label} has no table {', '.join(unknown)}")
        return request.model_dump(exclude_none=True)

    async def build_spec(self, target: Ingestion, context: RunContext) -> RunnerSpec:
        """Records on the run the version it runs, for Python code: commit after."""
        context.require_active(target.catalog)
        connection = target.connection
        secret = secret_of(connection, context.secret_box) if connection is not None else None
        source_volume = None
        if target.source_volume is not None:
            context.require_active(target.source_volume.catalog)
            await context.require_volume(target.source_volume, Access.READ)
            source_volume = _volume_source(target.source_volume, context.environment)
        if target.volume is not None:
            await context.require_volume(target.volume, Access.WRITE)
            destination = _volume_target(target, context.environment)
        else:
            # dlt keeps everything of the ingestion, its tables too, under <bucket>/<namespace>/.
            keys = await context.storage_keys(target.catalog, target.namespace)
            destination = _table_target(target, context.environment, keys)

        request = IngestionRunRequest.model_validate(context.run.parameters)
        select: list[str] | None = None
        if request.tables is not None:
            # The ingestion may have changed since the run was queued.
            select = [name for name in target.table_names if name in request.tables]
            if not select:
                raise RunCannotStart("None of the tables asked for is in the ingestion any more")

        if target.source_kind == python.KIND:
            return await _python_spec(target, context, secret, destination, request.full_refresh)

        spec = {
            "ingestion": target.runner_name,
            "kind": target.source_kind,
            "settings": connection.settings if connection is not None else {},
            "secret": secret,
            "auth": await context.auth(),
            "source": target.source,
            "source_volume": source_volume,
            "allow_private": context.environment.allow_private_sources,
            "target": destination,
            "full_refresh": request.full_refresh,
            "select": select,
        }
        return RunnerSpec(runner="dlt", internet=Internet.RUN, spec=spec)


async def _python_spec(
    target: Ingestion,
    context: RunContext,
    secret: str | None,
    destination: dict[str, Any],
    full_refresh: bool,
) -> RunnerSpec:
    """The spec of a Python ingestion: its published code, and its connection's settings
    and secret, which the code gets."""
    published = await published_code(context.session, target, context.run)
    if published is None:
        raise RunCannotStart(no_version(target))
    connection = target.connection
    spec = {
        "ingestion": target.runner_name,
        "kind": python.KIND,
        "source": target.source,
        "code": {"version": published.version, "files": published.files},
        "connection": None
        if connection is None
        else {"kind": connection.kind, "settings": code_settings(connection)},
        "secret": secret,
        "auth": await context.auth(),
        "allow_private": context.environment.allow_private_sources,
        "target": destination,
        "full_refresh": full_refresh,
    }
    return RunnerSpec(
        runner="dlt", internet=Internet.RUN, spec=spec, environment=published.environment
    )


def code_settings(connection: Connection) -> dict[str, Any]:
    """A connection's settings as Python code gets them: a custom connection's values by
    name, any other kind's settings as saved."""
    if connection.kind == CUSTOM.kind:
        return CustomSettings.model_validate(connection.settings).as_dict()
    return dict(connection.settings)


def _volume_source(volume: Volume, environment: RunEnvironment) -> dict[str, Any]:
    """The volume an ingestion reads files of. No storage key: the volume signer signs each
    request, for the run token."""
    catalog = volume.catalog
    return {
        "endpoint": environment.storage_endpoint,
        "region": environment.storage_region,
        "bucket": catalog.bucket,
        # Keys of its files start with it.
        "prefix": object_key(volume.id, ""),
        # The same as people name it, for _file_path and messages.
        "path": logical_path(catalog.sql_name, volume.namespace, volume.name, ""),
        "signer_uri": environment.volume_signer_uri,
    }


def _table_target(
    ingestion: Ingestion, environment: RunEnvironment, storage_keys: StorageKeys
) -> dict[str, Any]:
    """Tables of the ingestion's namespace, with `storage_keys` limited to the namespace, for
    dlt's own files."""
    catalog = ingestion.catalog
    return {
        "kind": "tables",
        "catalog_uri": environment.catalog_uri,
        # Lakekeeper finds a warehouse by its project and name.
        "warehouse": f"{catalog.project_id}/{catalog.sql_name}",
        "namespace": ingestion.namespace,
        "bucket": catalog.bucket,
        "storage": {
            "endpoint": environment.storage_endpoint,
            "region": environment.storage_region,
            "access_key": storage_keys.access_key,
            "secret_key": storage_keys.secret_key,
            "session_token": storage_keys.session_token,
        },
    }


def _volume_target(ingestion: Ingestion, environment: RunEnvironment) -> dict[str, Any]:
    """The ingestion's folder of its volume. No storage key: the volume signer signs each
    request, for the run token."""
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
        "path": logical_path(catalog.sql_name, volume.namespace, volume.name, ingestion.folder),
        "signer_uri": environment.volume_signer_uri,
    }


INGESTION_EXECUTOR = IngestionExecutor()
