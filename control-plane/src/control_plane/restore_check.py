"""Names what is broken after a restore: tables and views whose files are not all there, volumes
that cannot be listed, and catalogs that cannot be reached.

scripts/restore.sh runs it once everything but the orchestrator is up, in the control plane's
container: `python -m control_plane.restore_check`. It may run again at any time. It changes
nothing, and reads only the files that say which files a table has now.

What is broken goes to stdout, a line each, and how it goes to stderr. It fails only when it
could not check at all: that something is broken is for people to act on.
"""

import asyncio
import itertools
import sys
import time
from collections.abc import Callable, Sequence
from contextlib import AsyncExitStack
from typing import NamedTuple

import anyio
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.db import create_engine_and_sessions
from control_plane.errors import AppError
from control_plane.issuer.keys import KeyRing
from control_plane.issuer.service import Issuer, IssuerAuth
from control_plane.issuer.subjects import CATALOG_SERVER_AUDIENCE, CONTROL_PLANE
from control_plane.lakekeeper.client import LakekeeperClient, S3Storage
from control_plane.lakekeeper.iceberg import files, manifests
from control_plane.ports import (
    CatalogServer,
    CatalogServerUnreachableError,
    Namespace,
    ObjectStorage,
    ObjectStorageUnreachableError,
    StoredFileError,
    StoredObject,
    VolumeStorage,
)
from control_plane.projects.models import Project
from control_plane.s3.client import S3ObjectStorage, create_s3_client, create_sts_client
from control_plane.sealing import SecretBox
from control_plane.settings import get_settings
from control_plane.volumes.models import Volume
from control_plane.volumes.storage import S3VolumeStorage

# How many tables and views are checked before it says how far it is.
BATCH = 200
# How many requests are made at once: as many connections as the S3 client keeps open.
REQUESTS = 10
# How many files of a table are looked for in one turn, one after another.
FILES = 100


class Broken(NamedTuple):
    project: str
    # What it is and its name in SQL: "table lab.shop_raw.orders".
    what: str
    problem: str

    def __str__(self) -> str:
        return f"project {self.project}, {self.what}: {self.problem}"


class RestoreCheck:
    def __init__(
        self,
        catalog_server: CatalogServer,
        object_storage: ObjectStorage,
        volume_storage: VolumeStorage,
        tell: Callable[[str], None],
    ) -> None:
        self._catalog_server = catalog_server
        self._object_storage = object_storage
        self._volume_storage = volume_storage
        self._tell = tell
        self._requests = anyio.CapacityLimiter(REQUESTS)
        self._broken: list[Broken] = []

    async def run(self, session: AsyncSession) -> list[Broken]:
        """Checks every catalog of every project. Returns what is broken, by project and name."""
        started = time.monotonic()
        catalogs = (
            await session.execute(
                select(Catalog, Project.display_name)
                .join(Project, Project.id == Catalog.project_id)
                .where(Catalog.status == CatalogStatus.ACTIVE)
                .order_by(Project.display_name, Catalog.sql_name)
            )
        ).all()
        volumes = (await session.scalars(select(Volume).order_by(Volume.namespace))).all()
        objects = 0
        for catalog, project in catalogs:
            inside = [volume for volume in volumes if volume.catalog_id == catalog.id]
            objects += await self._check_catalog(project, catalog, inside)
        self._tell(
            f"Checked in {time.monotonic() - started:.0f} s: {objects} tables and views, "
            f"{len(volumes)} volumes. Broken: {len(self._broken)}"
        )
        return sorted(self._broken)

    async def _check_catalog(
        self, project: str, catalog: Catalog, volumes: Sequence[Volume]
    ) -> int:
        """Returns how many tables and views it has."""
        done = total = 0
        try:
            for volume in volumes:
                await self._check_volume(project, volume)
            found = await self._catalog_server.list_objects(catalog.id)
            objects = [(namespace, name) for namespace, name in found.values() if name is not None]
            total = len(objects)
            for batch in itertools.batched(objects, BATCH, strict=False):
                async with anyio.create_task_group() as group:
                    for namespace, name in batch:
                        group.start_soon(self._check_object, project, catalog, namespace, name)
                done += len(batch)
                self._tell(f"  {project}, {catalog.sql_name}: {done} of {total} tables and views")
        # What does not answer now is not waited for again with each of its tables.
        except* AppError as errors:
            left = f"{total - done} of its" if total else "its"
            problem = f"{_first(errors)}, {left} tables and views not checked"
            self._broken.append(Broken(project, f"catalog {catalog.sql_name}", problem))
        return total

    async def _check_volume(self, project: str, volume: Volume) -> None:
        try:
            await self._volume_storage.list(volume.catalog.bucket, volume.id, "", None, 1)
        except ObjectStorageUnreachableError:
            raise
        except AppError as exc:
            self._broken.append(Broken(project, f"volume {volume.full_name}", str(exc)))

    async def _check_object(
        self, project: str, catalog: Catalog, namespace: Namespace, name: str
    ) -> None:
        kind = "table"
        try:
            async with self._requests:
                stored = await self._catalog_server.find_stored(catalog.id, namespace, name)
            if stored is None:
                return  # dropped meanwhile
            kind = stored.kind
            problem = await self._look_for_files(stored)
        except CatalogServerUnreachableError, ObjectStorageUnreachableError:
            raise
        except AppError as exc:
            problem = str(exc)
        except Exception as exc:  # whatever a damaged file leads to
            problem = f"cannot be read ({type(exc).__name__}: {exc})"
        if problem is not None:
            full_name = ".".join([catalog.sql_name, *namespace, name])
            self._broken.append(Broken(project, f"{kind} {full_name}", problem))

    async def _look_for_files(self, stored: StoredObject) -> str | None:
        """What is wrong with the first of its files that is not there."""
        needed: set[str] = set()
        try:
            await self._check_files([stored.metadata_file])
            if stored.manifest_list is not None:
                for manifest in manifests(await self._read(stored.manifest_list)):
                    needed.update(files(await self._read(manifest)))
        except StoredFileError as exc:
            return f"metadata file {exc}"
        try:
            await self._check_files(sorted(needed))
        except StoredFileError as exc:
            return f"data file {exc}"
        return None

    async def _read(self, location: str) -> bytes:
        async with self._requests:
            return await self._object_storage.read_file(location)

    async def _check_files(self, locations: Sequence[str]) -> None:
        errors: list[AppError] = []

        async def check(some: Sequence[str]) -> None:
            async with self._requests:
                if errors:
                    return
                try:
                    await self._object_storage.check_files(some)
                except AppError as exc:
                    errors.append(exc)

        async with anyio.create_task_group() as group:
            for some in itertools.batched(locations, FILES, strict=False):
                group.start_soon(check, some)
        if errors:
            raise errors[0]


def _first(errors: BaseExceptionGroup) -> BaseException:
    error = errors.exceptions[0]
    return _first(error) if isinstance(error, BaseExceptionGroup) else error


async def main() -> None:
    settings = get_settings()
    s3_keys = settings.s3_access_key, settings.s3_secret_key.get_secret_value()
    s3 = create_s3_client(settings.s3_endpoint, settings.s3_region, *s3_keys)
    sts = create_sts_client(settings.s3_endpoint, settings.s3_region, *s3_keys)
    engine, open_session = create_engine_and_sessions(settings.database_url)
    keys = KeyRing(open_session, SecretBox(settings.secrets_encryption_key.get_secret_value()))
    async with AsyncExitStack() as stack:
        stack.push_async_callback(engine.dispose)
        await keys.refresh()
        # As the control plane, which may read every catalog.
        sign_in = IssuerAuth(
            Issuer(settings.issuer_url, keys), CONTROL_PLANE, CATALOG_SERVER_AUDIENCE
        )
        lakekeeper = await stack.enter_async_context(
            httpx.AsyncClient(base_url=settings.lakekeeper_url, timeout=30, auth=sign_in)
        )
        volume_http = await stack.enter_async_context(httpx.AsyncClient())
        session = await stack.enter_async_context(open_session())
        check = RestoreCheck(
            LakekeeperClient(
                lakekeeper, S3Storage(settings.s3_endpoint, settings.s3_region, *s3_keys)
            ),
            S3ObjectStorage(s3, sts),
            S3VolumeStorage(s3, volume_http, *s3_keys),
            tell=lambda line: print(line, file=sys.stderr, flush=True),
        )
        for broken in await check.run(session):
            print(broken)


if __name__ == "__main__":
    asyncio.run(main())
