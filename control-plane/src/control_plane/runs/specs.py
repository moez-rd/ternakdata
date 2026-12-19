"""Builds the runner's spec for a run the orchestrator claimed.

The orchestrator has no secrets of its own: it asks the control plane for each run's
spec (through runs/internal.py), and the control plane decrypts what it needs here. A
run signs in to the catalog server with run tokens (runs/tokens.py), never with a secret
of the IdP. The dlt runner also writes its own files beside the tables, with storage
keys that reach only its namespace and expire when the run must have ended. Reading files of
a volume, or copying files into one, it gets no storage key: the volume signer signs each
request, with a run token that reads the volume's catalog or writes the target's.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.connections.service import secret_of
from control_plane.errors import UnreadableSecretError
from control_plane.ingestions.models import Ingestion
from control_plane.ingestions.spec import (
    ingestion_spec,
    table_target,
    volume_source,
    volume_target,
)
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import Access
from control_plane.ports import ObjectStorage
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import Run
from control_plane.runs.schemas import IngestionRunRequest
from control_plane.runs.tokens import issue_run_token
from control_plane.sealing import SecretBox
from control_plane.targets.models import Target
from control_plane.transformations.kinds.registry import kind_of
from control_plane.transformations.models import Transformation
from control_plane.transformations.service import code_secret_of
from control_plane.transformations.spec import transformation_spec


class RunCannotStart(Exception):
    """The run's target cannot be run as it is. The message is safe to show."""


class RunAuth:
    """Makes the `auth` of each catalog in a run's spec: a run token, and where to renew it."""

    def __init__(self, issuer: Issuer, environment: RunEnvironment, run: Run) -> None:
        self._issuer = issuer
        self._environment = environment
        self._run = run

    def __call__(self, catalog: Catalog, access: Access) -> dict[str, Any]:
        token = issue_run_token(
            self._issuer, self._run.id, catalog.id, access, self._environment.run_token_lifetime
        )
        return {"token": token.value, "exchange_url": self._issuer.token_endpoint}


class Internet(StrEnum):
    """How long a run's container may reach the internet. Besides, it reaches only the
    control plane, the catalog server and the object storage."""

    # The whole run: ingestions read outside systems.
    RUN = "run"
    # Only while the runner fetches the code (a Git repository, dbt packages): the
    # orchestrator takes the run off the internet before any of the code runs.
    FETCH = "fetch"


@dataclass(frozen=True)
class RunnerSpec:
    """What the orchestrator starts for a run."""

    # The runner, `<runner>-runner` in the runner image.
    runner: str
    internet: Internet
    # Holds secrets: never log it.
    spec: dict[str, Any]


async def build_spec(
    session: AsyncSession,
    run: Run,
    secret_box: SecretBox,
    environment: RunEnvironment,
    issuer: Issuer,
    object_storage: ObjectStorage,
) -> RunnerSpec:
    """The runner for the run, and its spec.

    Raises RunCannotStart when the target cannot be run, saying why.
    """
    target = await session.get(Target, run.target_id)
    auth = RunAuth(issuer, environment, run)
    try:
        match target:
            case Ingestion() as ingestion:
                spec = await _ingestion(
                    ingestion, run, secret_box, environment, auth, object_storage
                )
                return RunnerSpec(runner="dlt", internet=Internet.RUN, spec=spec)
            case Transformation() as transformation:
                spec = await _transformation(
                    session, transformation, run, secret_box, environment, auth
                )
                runner = kind_of(transformation.transformation_kind).runner
                return RunnerSpec(runner=runner, internet=Internet.FETCH, spec=spec)
    except UnreadableSecretError as exc:
        raise RunCannotStart(str(exc)) from None
    raise RunCannotStart("The run belongs to no runnable target")


async def _ingestion(
    ingestion: Ingestion,
    run: Run,
    secret_box: SecretBox,
    environment: RunEnvironment,
    auth: RunAuth,
    object_storage: ObjectStorage,
) -> dict[str, Any]:
    _check_active(ingestion.catalog)
    connection = ingestion.connection
    secret = secret_of(connection, secret_box) if connection is not None else None
    catalog_auth = auth(ingestion.catalog, Access.WRITER)
    source = None
    if ingestion.source_volume is not None:
        read = ingestion.source_volume.catalog
        _check_active(read)
        source = volume_source(ingestion.source_volume, environment, auth(read, Access.READER))
    if ingestion.volume is not None:
        target = volume_target(ingestion, environment, catalog_auth)
    else:
        # dlt keeps everything of the ingestion, its tables too, under <bucket>/<namespace>/.
        keys = await object_storage.keys_for(
            ingestion.catalog.bucket, ingestion.namespace, environment.storage_key_lifetime
        )
        target = table_target(ingestion, environment, catalog_auth, keys)
    spec = ingestion_spec(ingestion, secret, environment, target, source)
    request = IngestionRunRequest.model_validate(run.parameters)
    spec["full_refresh"] = request.full_refresh
    spec["select"] = None
    if request.tables is not None:
        # The ingestion may have changed since the run was queued.
        spec["select"] = [name for name in ingestion.table_names if name in request.tables]
        if not spec["select"]:
            raise RunCannotStart("None of the tables asked for is in the ingestion any more")
    return spec


async def _transformation(
    session: AsyncSession,
    transformation: Transformation,
    run: Run,
    secret_box: SecretBox,
    environment: RunEnvironment,
    auth: RunAuth,
) -> dict[str, Any]:
    _check_active(transformation.catalog)
    secret = code_secret_of(transformation, secret_box)
    # Every active catalog of the project: models may read sources from any of them.
    catalogs = await session.scalars(
        select(Catalog)
        .where(
            Catalog.project_id == transformation.project_id,
            Catalog.status == CatalogStatus.ACTIVE,
        )
        .order_by(Catalog.slug)
    )
    return transformation_spec(
        transformation, catalogs.all(), secret, environment, auth, run.parameters
    )


def _check_active(catalog: Catalog) -> None:
    if catalog.status != CatalogStatus.ACTIVE:
        raise RunCannotStart(f"Catalog '{catalog.slug}' is not active")
