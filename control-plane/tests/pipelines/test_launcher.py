from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import OidcClient
from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.connections.schemas import ConnectionCreate
from control_plane.connections.service import ConnectionService
from control_plane.pipelines.models import Pipeline
from control_plane.pipelines.schemas import PipelineCreate
from control_plane.pipelines.service import PipelineService
from control_plane.projects.schemas import ProjectCreate
from control_plane.projects.service import ProjectService
from control_plane.runs.launcher import RunLauncher
from control_plane.runs.models import Run, RunStatus
from control_plane.sealing import SecretBox
from tests.conftest import (
    RUN_ENVIRONMENT,
    FakeCatalogServer,
    FakeJobRunner,
    FakeObjectStorage,
    FakeSourceDatabase,
)

pytestmark = pytest.mark.anyio


@pytest.fixture
async def pipeline(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    secret_box: SecretBox,
    run_launcher: RunLauncher,
) -> Pipeline:
    """Pipeline shop of project sales: shop's public.orders into lab.shop_raw."""
    admin = LOCAL_PRINCIPAL
    await ProjectService(session, catalog_server, admin).create(
        ProjectCreate(slug="sales", display_name="Sales")
    )
    await CatalogService(session, catalog_server, object_storage, admin).create(
        "sales", CatalogCreate(slug="lab", display_name="Lab")
    )
    await ConnectionService(session, FakeSourceDatabase(), secret_box, admin).create(
        "sales",
        ConnectionCreate.model_validate(
            {
                "slug": "shop",
                "display_name": "Shop",
                "settings": {"host": "db", "database": "shop", "user": "reader"},
                "password": "s3cret",
            }
        ),
    )
    return await PipelineService(session, run_launcher, admin).create(
        "sales",
        PipelineCreate.model_validate(
            {
                "slug": "shop",
                "display_name": "Shop",
                "connection": "shop",
                "catalog": "lab",
                "namespace": "shop_raw",
                "tables": [{"name": "orders", "mode": "replace"}],
            }
        ),
    )


async def start(session: AsyncSession, launcher: RunLauncher) -> Run:
    """Starts a run of shop, waits for it to end, and returns it."""
    run = await PipelineService(session, launcher, LOCAL_PRINCIPAL).start_run("sales", "shop")
    await launcher.wait()
    return run


@pytest.mark.usefixtures("pipeline")
async def test_undecryptable_password_fails_the_run(
    session: AsyncSession, ingest_runner: FakeJobRunner, dbt_runner: FakeJobRunner
) -> None:
    other_key = SecretBox("another-test-key-that-is-long-enough")
    launcher = RunLauncher(
        lambda: nullcontext(session),
        ingest_runner=ingest_runner,
        dbt_runner=dbt_runner,
        secret_box=other_key,
        environment=RUN_ENVIRONMENT,
    )

    run = await start(session, launcher)

    assert run.status == RunStatus.FAILED
    assert run.error == "The password of connection 'shop' cannot be decrypted: enter it again"
    assert ingest_runner.specs == []


@pytest.mark.parametrize(("token_scope", "scope"), [(None, "openid"), ("lk", "lk")])
@pytest.mark.usefixtures("pipeline")
async def test_runner_signs_in_as_the_control_plane(
    session: AsyncSession,
    ingest_runner: FakeJobRunner,
    dbt_runner: FakeJobRunner,
    secret_box: SecretBox,
    token_scope: str | None,
    scope: str,
) -> None:
    async def metadata() -> Any:
        return SimpleNamespace(token_endpoint="http://idp.test/token")

    oidc = SimpleNamespace(
        metadata=metadata, config=SimpleNamespace(client_id="cp", client_secret="cp-secret")
    )
    environment = replace(RUN_ENVIRONMENT, oidc=cast(OidcClient, oidc), token_scope=token_scope)
    launcher = RunLauncher(
        lambda: nullcontext(session),
        ingest_runner=ingest_runner,
        dbt_runner=dbt_runner,
        secret_box=secret_box,
        environment=environment,
    )

    await start(session, launcher)

    assert ingest_runner.specs[0]["target"]["auth"] == {
        "token_url": "http://idp.test/token",
        "client_id": "cp",
        "client_secret": "cp-secret",
        "scope": scope,
    }


async def test_interrupted_runs_are_closed(
    session: AsyncSession, pipeline: Pipeline, run_launcher: RunLauncher
) -> None:
    session.add(Run(pipeline_id=pipeline.id, status=RunStatus.RUNNING))
    await session.commit()

    await run_launcher.fail_interrupted()

    run = await session.scalar(select(Run).execution_options(populate_existing=True))
    assert run is not None
    assert (run.status, run.error) == (
        RunStatus.FAILED,
        "Interrupted: the control plane stopped during the run",
    )
    assert run.finished_at is not None
