from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.auth.oidc import OidcClient
from control_plane.auth.principal import LOCAL_PRINCIPAL
from control_plane.catalogs.schemas import CatalogCreate
from control_plane.catalogs.service import CatalogService
from control_plane.projects.schemas import ProjectCreate
from control_plane.projects.service import ProjectService
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.launcher import RunLauncher
from control_plane.runs.models import Run, RunStatus
from control_plane.sealing import SecretBox
from control_plane.transformations.schemas import TransformationCreate
from control_plane.transformations.service import TransformationService
from tests.conftest import RUN_ENVIRONMENT, FakeCatalogServer, FakeJobRunner, FakeObjectStorage

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
async def shop(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    secret_box: SecretBox,
    run_launcher: RunLauncher,
) -> None:
    """Transformation shop of project sales, from a private repository, into lab."""
    admin = LOCAL_PRINCIPAL
    await ProjectService(session, catalog_server, admin).create(
        ProjectCreate(slug="sales", display_name="Sales")
    )
    await CatalogService(session, catalog_server, object_storage, admin).create(
        "sales", CatalogCreate(slug="lab", display_name="Lab")
    )
    await TransformationService(session, run_launcher, secret_box, admin).create(
        "sales",
        TransformationCreate.model_validate(
            {
                "slug": "shop",
                "display_name": "Shop",
                "repository_url": "https://git.example.com/analytics.git",
                "git_token": "glpat-s3cret",
                "catalog": "lab",
                "namespace": "analytics",
            }
        ),
    )


def launcher(
    session: AsyncSession,
    dbt_runner: FakeJobRunner,
    secret_box: SecretBox,
    environment: RunEnvironment = RUN_ENVIRONMENT,
) -> RunLauncher:
    return RunLauncher(
        lambda: nullcontext(session),
        ingest_runner=FakeJobRunner(dbt_runner.outcome),
        dbt_runner=dbt_runner,
        secret_box=secret_box,
        environment=environment,
    )


async def start(session: AsyncSession, launcher: RunLauncher, secret_box: SecretBox) -> Run:
    service = TransformationService(session, launcher, secret_box, LOCAL_PRINCIPAL)
    run = await service.start_run("sales", "shop")
    await launcher.wait()
    return run


async def test_undecryptable_token_fails_the_run(
    session: AsyncSession, dbt_runner: FakeJobRunner
) -> None:
    other_key = SecretBox("another-test-key-that-is-long-enough")

    run = await start(session, launcher(session, dbt_runner, other_key), other_key)

    assert run.status == RunStatus.FAILED
    assert run.error == (
        "The access token of transformation 'shop' cannot be decrypted: enter it again"
    )
    assert run.nodes == []
    assert dbt_runner.specs == []


@pytest.mark.parametrize(
    ("spark_token_url", "token_url"),
    [(None, "http://idp.test/token"), ("http://idp:8080/token", "http://idp:8080/token")],
)
async def test_spark_signs_in_as_the_control_plane(
    session: AsyncSession,
    dbt_runner: FakeJobRunner,
    secret_box: SecretBox,
    spark_token_url: str | None,
    token_url: str,
) -> None:
    async def metadata() -> Any:
        return SimpleNamespace(token_endpoint="http://idp.test/token")

    oidc = SimpleNamespace(
        metadata=metadata, config=SimpleNamespace(client_id="cp", client_secret="cp-secret")
    )
    environment = replace(
        RUN_ENVIRONMENT, oidc=cast(OidcClient, oidc), spark_token_url=spark_token_url
    )

    await start(session, launcher(session, dbt_runner, secret_box, environment), secret_box)

    (catalog,) = dbt_runner.specs[0]["spark"]["catalogs"]
    assert catalog["auth"] == {
        "token_url": token_url,
        "client_id": "cp",
        "client_secret": "cp-secret",
        "scope": "openid",
    }
