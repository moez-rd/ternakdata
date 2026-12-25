import asyncio
import hashlib
import os
from collections.abc import AsyncGenerator, AsyncIterator, Generator, Mapping, Sequence, Set
from contextlib import nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
import sqlglot
from fastapi import FastAPI
from sqlalchemy import func, make_url, text, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool
from sqlglot import exp

from control_plane.auth.authenticator import Authenticator
from control_plane.auth.principal import LOCAL_PRINCIPAL, Principal
from control_plane.db import Base
from control_plane.errors import ConflictError, InvalidRequestError
from control_plane.grants.applier import AccessApplier, apply_changes
from control_plane.issuer.keys import KeyRing
from control_plane.issuer.service import Issuer
from control_plane.issuer.subjects import CONTROL_PLANE, Access, ProjectSubject, SubjectRole
from control_plane.main import create_app
from control_plane.oauth.clients import ClientResolver
from control_plane.ports import (
    AccessFix,
    CatalogNotEmptyError,
    CatalogObjectNotFoundError,
    CatalogServerError,
    CatalogServerUnreachableError,
    Column,
    Namespace,
    NamespaceNotEmptyError,
    ObjectStorageUnreachableError,
    QueryArg,
    QueryCatalog,
    QueryFailedError,
    QueryResult,
    ResultColumn,
    RunOutputNotFoundError,
    Snapshot,
    StorageKeys,
    StoredFileError,
    StoredObject,
    Table,
    TableNotFoundError,
    UnknownCatalogError,
    VolumeDownload,
    VolumeEntry,
    VolumeListing,
    VolumeObjectNotFoundError,
    VolumePart,
    VolumeRangeError,
    VolumeUploadNotFoundError,
)
from control_plane.runs.environment import RunEnvironment
from control_plane.runs.models import Run, RunLog, RunStatus
from control_plane.runtime import Runtime
from control_plane.sealing import SecretBox
from control_plane.volumes.paths import object_key
from control_plane.volumes.signer import VolumeSigner
from control_plane.volumes.uploads import UploadLimits
from control_plane.workspaces.limits import WorkspaceLimits
from ternakdata_connectors.base import (
    Probe,
    RequestError,
    Sample,
    SourceColumn,
    SourceError,
    SourceObject,
)
from tests.naming import NamingTransport


def make_table(namespace: Namespace = ("bronze",), name: str = "orders") -> Table:
    """A small partitioned table with one snapshot."""
    return Table(
        namespace=namespace,
        name=name,
        location=f"s3://bucket/{'/'.join(namespace)}/{name}",
        format_version=2,
        columns=[
            Column(name="id", type="long", required=True, doc=None),
            Column(name="amount", type="decimal(10, 2)", required=False, doc="In rupiah"),
            Column(name="created_at", type="timestamptz", required=True, doc=None),
        ],
        partitioning=["day(created_at)"],
        current_snapshot=Snapshot(
            id=42,
            committed_at=datetime(2026, 12, 1, 8, 0, tzinfo=UTC),
            operation="append",
            total_records=1200,
        ),
        snapshot_count=3,
        properties={"write.format.default": "parquet"},
    )


class AccessRefusedError(Exception):
    """The catalog server's 403: the subject may read the object, but not change it."""


class FakeCatalogServer:
    """In-memory CatalogServer. Set `fail = True` to simulate an unreachable catalog server.

    The port's methods act as the control plane, who may do everything. `signed_in` acts as
    any other subject, held to its grants and to what it owns, as Lakekeeper does.
    """

    def __init__(self) -> None:
        self.projects: dict[UUID, str] = {}
        self.catalogs: dict[UUID, str] = {}  # catalog id → bucket
        self.non_empty: set[UUID] = set()  # catalogs that still hold namespaces
        # catalog id → namespace → table name → table. Fill with add_namespace/add_table.
        self.contents: dict[UUID, dict[Namespace, dict[str, Table]]] = {}
        # (catalog id, namespace) → the names of its views.
        self.views: dict[tuple[UUID, Namespace], set[str]] = {}
        # How tables and views are stored, for those where a test says so.
        self.stored: dict[tuple[UUID, Namespace, str], StoredObject] = {}
        # Who created each namespace (its name is None), table and view, and so owns it.
        # What add_namespace and add_table put there has no owner.
        self.owners: dict[tuple[UUID, Namespace, str | None], str] = {}
        # The place of each namespace (its name is None), table and view that was looked up.
        self.places: dict[tuple[UUID, Namespace, str | None], str] = {}
        # Who is in each role, and what each role and subject is given: on which catalog, by
        # its id, or on which other object, by its place.
        self.role_members: dict[SubjectRole, frozenset[ProjectSubject]] = {}
        self.role_access: dict[tuple[UUID | str, SubjectRole], Access] = {}
        self.subject_access: dict[tuple[UUID | str, ProjectSubject], Access] = {}
        self.operator_subjects: set[str] = set()
        # What only someone with access to the catalog server itself can give: rights on a whole
        # project or over a role, by whom; other roles; and catalogs without managed access.
        self.project_rights: dict[UUID, set[str]] = {}
        self.role_rights: dict[SubjectRole, set[str]] = {}
        self.unmanaged: set[UUID] = set()
        # Every subject that was given anything, until it is forgotten.
        self.subjects: set[str] = set()
        # The place of each set_access, in order.
        self.access_changes: list[str] = []
        self.fail = False
        # The role whose next change fails, once: a request that stops halfway.
        self.fail_once_at: SubjectRole | None = None

    async def create_project(self, project_id: UUID, name: str) -> str:
        self._check()
        self.projects[project_id] = name
        return str(project_id)

    async def delete_project(self, project_id: UUID) -> None:
        self._check()
        self.projects.pop(project_id, None)
        self.role_members = {
            role: members
            for role, members in self.role_members.items()
            if role.project_id != project_id
        }
        self.subjects = {s for s in self.subjects if not s.startswith(f"project:{project_id}:")}

    async def create_catalog(
        self, project_id: UUID, catalog_id: UUID, name: str, bucket: str
    ) -> None:
        self._check()
        self.catalogs[catalog_id] = bucket

    async def delete_catalog(self, catalog_id: UUID) -> None:
        self._check()
        if catalog_id in self.non_empty:
            raise CatalogNotEmptyError("The catalog still holds namespaces or tables.")
        self.catalogs.pop(catalog_id, None)
        self.contents.pop(catalog_id, None)
        self.views = {key: names for key, names in self.views.items() if key[0] != catalog_id}
        self.owners = {key: owner for key, owner in self.owners.items() if key[0] != catalog_id}
        self._forget_access(catalog_id)

    def _forget_access(self, on: UUID | str) -> None:
        self.role_access = {k: a for k, a in self.role_access.items() if k[0] != on}
        self.subject_access = {k: a for k, a in self.subject_access.items() if k[0] != on}

    def _forget_object(self, catalog_id: UUID, namespace: Namespace, name: str | None) -> None:
        """Its owner and access go with an object."""
        self.owners.pop((catalog_id, namespace, name), None)
        if place := self.places.pop((catalog_id, namespace, name), None):
            self._forget_access(place)

    async def manage_access(self, catalog_id: UUID) -> bool:
        self._check()
        was_not = catalog_id in self.unmanaged
        self.unmanaged.discard(catalog_id)
        return was_not

    async def set_role_members(
        self, role: SubjectRole, members: Set[ProjectSubject]
    ) -> list[AccessFix]:
        self._check_role(role)
        before = self.role_members.get(role, frozenset())
        self.role_members[role] = frozenset(members)
        self.subjects |= {str(member) for member in members}
        return _fixes(
            {(f"role {role}", who) for who in before}, {(f"role {role}", who) for who in members}
        )

    async def delete_role(self, role: SubjectRole) -> None:
        self._check_role(role)
        self.role_members.pop(role, None)
        self.role_access = {k: a for k, a in self.role_access.items() if k[1] != role}

    async def set_roles(
        self, project_id: UUID, members: Mapping[SubjectRole, Set[ProjectSubject]]
    ) -> list[AccessFix]:
        self._check()
        fixes = _fixes({("project", who) for who in self.project_rights.pop(project_id, set())})
        for role in [r for r in self.role_members if r.project_id == project_id]:
            if role not in members:
                del self.role_members[role]
                self.role_access = {k: a for k, a in self.role_access.items() if k[1] != role}
                fixes.append(AccessFix(False, "all access", str(role)))
        for role, subjects in members.items():
            fixes += await self.set_role_members(role, subjects)
            fixes += _fixes({(f"role {role}", who) for who in self.role_rights.pop(role, set())})
        return fixes

    async def find_object(
        self, catalog_id: UUID, namespace: Namespace = (), table: str | None = None
    ) -> str | None:
        self._check()
        if not namespace:
            return f"catalog/{catalog_id}"
        asked = (tuple(level.lower() for level in namespace), table and table.lower())
        for levels, name in self._objects(catalog_id):
            if (tuple(level.lower() for level in levels), name and name.lower()) == asked:
                return self._place(catalog_id, levels, name)
        return None

    def _place(self, catalog_id: UUID, namespace: Namespace, name: str | None) -> str:
        return self.places.setdefault((catalog_id, namespace, name), f"object/{uuid4()}")

    async def list_objects(self, catalog_id: UUID) -> dict[str, tuple[Namespace, str | None]]:
        self._check()
        return {
            self._place(catalog_id, namespace, name): (namespace, name)
            for namespace, name in self._objects(catalog_id)
        }

    def _objects(self, catalog_id: UUID) -> list[tuple[Namespace, str | None]]:
        """Every namespace (its name is None), table and view of the catalog."""
        contents = self.contents.get(catalog_id, {})
        views = [(key[1], name) for key, names in self.views.items() for name in names]
        return [
            *((namespace, None) for namespace in contents),
            *((namespace, name) for namespace, tables in contents.items() for name in tables),
            *(view for view in views if view[0] in contents),
        ]

    async def set_access(
        self, place: str, access: Mapping[ProjectSubject | SubjectRole, Access]
    ) -> list[AccessFix]:
        self._check()
        self.access_changes.append(place)
        for holder in access:
            if isinstance(holder, SubjectRole):
                self._check_role(holder)
                self.role_members.setdefault(holder, frozenset())
        kind, _, id_ = place.partition("/")
        on = UUID(id_) if kind == "catalog" else place
        if isinstance(on, UUID):
            if on not in self.catalogs:
                raise CatalogServerError(f"Catalog {on} does not exist")
        elif place not in self.places.values():
            return []  # it is gone
        before = self._given_on(on)
        self._forget_access(on)
        for holder, given in access.items():
            if isinstance(holder, SubjectRole):
                self.role_access[on, holder] = given
            else:
                self.subject_access[on, holder] = given
                self.subjects.add(str(holder))
        # Its creator keeps only what it is given.
        owned = {key for key in self.owners if self.places.get(key) == place}
        for key in owned:
            if self.owners[key] != CONTROL_PLANE:
                before.add(("ownership", self.owners.pop(key)))
        return _fixes(before, self._given_on(on))

    def _given_on(self, on: UUID | str) -> set[tuple[str, object]]:
        held = [*self.role_access.items(), *self.subject_access.items()]
        return {(access.value, holder) for (place, holder), access in held if place == on}

    def _check_role(self, role: SubjectRole) -> None:
        self._check()
        if role.project_id not in self.projects:
            raise CatalogServerError(f"Project {role.project_id} does not exist")
        if role == self.fail_once_at:
            self.fail_once_at = None
            raise CatalogServerUnreachableError("Catalog server is unreachable")

    async def forget_subject(self, subject: str) -> None:
        self._check()
        self.subject_access = {k: a for k, a in self.subject_access.items() if str(k[1]) != subject}
        self.owners = {key: who for key, who in self.owners.items() if who != subject}
        self.role_members = {
            role: frozenset(m for m in members if str(m) != subject)
            for role, members in self.role_members.items()
        }
        self.operator_subjects.discard(subject)
        self.subjects.discard(subject)

    async def forget_others(self, subjects: Set[str]) -> list[str]:
        others = sorted(self.subjects - subjects - {CONTROL_PLANE})
        for subject in others:
            await self.forget_subject(subject)
        return others

    async def set_operators(self, subjects: Set[str]) -> list[AccessFix]:
        self._check()
        before = self.operator_subjects - {CONTROL_PLANE}
        self.operator_subjects = {*subjects, *(self.operator_subjects & {CONTROL_PLANE})}
        self.subjects |= subjects
        return _fixes({("operator", s) for s in before}, {("operator", s) for s in subjects})

    async def add_operator(self, subject: str) -> None:
        self._check()
        self.operator_subjects.add(subject)
        self.subjects.add(subject)

    def add_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        """Adds the namespace and each of its parents, as creating it in Spark would need."""
        contents = self.contents.setdefault(catalog_id, {})
        for depth in range(1, len(namespace) + 1):
            contents.setdefault(namespace[:depth], {})

    def add_table(self, catalog_id: UUID, table: Table) -> None:
        self.add_namespace(catalog_id, table.namespace)
        self.contents[catalog_id][table.namespace][table.name] = table

    async def create_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        self._check()
        if namespace[:-1] and namespace[:-1] not in self.contents.get(catalog_id, {}):
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(namespace[:-1])} does not exist")
        self.create_as(CONTROL_PLANE, catalog_id, namespace)

    def create_as(self, subject: str, catalog_id: UUID, namespace: Namespace) -> None:
        """Creates the namespace, and its missing parents, owned by `subject`."""
        existing = set(self.contents.get(catalog_id, {}))
        self.add_namespace(catalog_id, namespace)
        for created in self.contents[catalog_id].keys() - existing:
            self.owners[catalog_id, created, None] = subject

    async def drop_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        self._check()
        contents = self.contents.get(catalog_id, {})
        if namespace not in contents:
            return
        inside = [ns for ns in contents if ns != namespace and ns[: len(namespace)] == namespace]
        if contents[namespace] or self.views.get((catalog_id, namespace)) or inside:
            raise NamespaceNotEmptyError(f"Namespace {'.'.join(namespace)} is not empty")
        del contents[namespace]
        self._forget_object(catalog_id, namespace, None)

    async def list_namespaces(self, catalog_id: UUID, parent: Namespace = ()) -> list[Namespace]:
        self._check()
        contents = self.contents.get(catalog_id, {})
        if parent and parent not in contents:
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(parent)} does not exist")
        # Reversed: the catalog server promises no order, so the service has to sort.
        return sorted(
            (ns for ns in contents if len(ns) == len(parent) + 1 and ns[: len(parent)] == parent),
            reverse=True,
        )

    async def list_tables(self, catalog_id: UUID, namespace: Namespace) -> list[str]:
        return sorted(self._namespace(catalog_id, namespace), reverse=True)

    async def load_table(self, catalog_id: UUID, namespace: Namespace, name: str) -> Table:
        tables = self._namespace(catalog_id, namespace)
        if name not in tables:
            raise CatalogObjectNotFoundError(f"Table {name} does not exist")
        return tables[name]

    async def find_stored(
        self, catalog_id: UUID, namespace: Namespace, name: str
    ) -> StoredObject | None:
        self._check()
        return self.stored.get((catalog_id, namespace, name))

    def _namespace(self, catalog_id: UUID, namespace: Namespace) -> dict[str, Table]:
        self._check()
        tables = self.contents.get(catalog_id, {}).get(namespace)
        if tables is None:
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(namespace)} does not exist")
        return tables

    def _check(self) -> None:
        if self.fail:
            raise CatalogServerUnreachableError("Catalog server is unreachable")

    def signed_in(self, subject: ProjectSubject | str) -> SignedIn:
        return SignedIn(self, str(subject))

    def access(
        self, subject: str, catalog_id: UUID, namespace: Namespace = (), name: str | None = None
    ) -> Access | None:
        """What `subject` may do with a catalog, a namespace or a table or view in it, and
        with all it holds. None: nothing, not even see that it exists."""
        if subject in self.operator_subjects:
            return Access.WRITE
        # The object itself and the namespaces around it: owning one reaches all in it.
        around = [(catalog_id, namespace[:depth], None) for depth in range(1, len(namespace) + 1)]
        if any(self.owners.get(key) == subject for key in [*around, (catalog_id, namespace, name)]):
            return Access.WRITE
        within = {
            catalog_id,
            *(self.places.get(k) for k in [*around, (catalog_id, namespace, name)]),
        }
        granted = {
            access
            for (on, grantee), access in self.subject_access.items()
            if on in within and str(grantee) == subject
        }
        granted |= {
            access
            for (on, role), access in self.role_access.items()
            if on in within and subject in map(str, self.role_members[role])
        }
        if Access.WRITE in granted:
            return Access.WRITE
        return Access.READ if granted else None

    def opens(self, subject: str, catalog_id: UUID) -> bool:
        """Whether `subject` has access to anything in the catalog. Else it does not find it."""
        objects = [((), None), *self._objects(catalog_id)]
        return any(self.access(subject, catalog_id, *found) is not None for found in objects)

    def rename(self, catalog_id: UUID, namespace: Namespace, name: str, new_name: str) -> None:
        """Renames a table. It keeps its place, and so its owner and access."""
        tables = self.contents[catalog_id][namespace]
        tables[new_name] = tables.pop(name)
        for kept in (self.owners, self.places):
            if (found := kept.pop((catalog_id, namespace, name), None)) is not None:
                kept[catalog_id, namespace, new_name] = found


def _fixes(
    before: Set[tuple[str, object]], after: Set[tuple[str, object]] = frozenset()
) -> list[AccessFix]:
    return [
        AccessFix(given, right, str(holder))
        for given, changed in ((False, before - after), (True, after - before))
        for right, holder in sorted(changed, key=str)
    ]


class SignedIn:
    """The catalog server as one subject finds it with its token: what a query or a run may
    do there.

    Raises CatalogObjectNotFoundError for what is missing or the subject may not see, which
    look the same to it, and AccessRefusedError for a change to what it may only read.
    """

    def __init__(self, server: FakeCatalogServer, subject: str) -> None:
        self.server = server
        self.subject = subject

    def read(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        """Reads the table or view."""
        self._find(catalog_id, namespace, name)

    def write(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        """Commits to the table or view."""
        self._find(catalog_id, namespace, name)
        self._require(Access.WRITE, catalog_id, namespace, name)

    def drop(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        self.write(catalog_id, namespace, name)
        self.server.contents[catalog_id][namespace].pop(name, None)
        self.server.views.get((catalog_id, namespace), set()).discard(name)
        self.server._forget_object(catalog_id, namespace, name)

    def create_namespace(self, catalog_id: UUID, namespace: Namespace) -> None:
        self._require(Access.WRITE, catalog_id, namespace[:-1])
        if namespace in self.server.contents.get(catalog_id, {}):
            raise ConflictError(f"Namespace {'.'.join(namespace)} already exists")
        self.server.create_as(self.subject, catalog_id, namespace)

    def create_table(self, catalog_id: UUID, table: Table) -> None:
        self._claim(catalog_id, table.namespace, table.name)
        self.server.contents[catalog_id][table.namespace][table.name] = table

    def create_view(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        self._claim(catalog_id, namespace, name)
        self.server.views.setdefault((catalog_id, namespace), set()).add(name)

    def _claim(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        """Makes the subject the owner of a new table or view."""
        self._require(Access.READ, catalog_id, namespace)
        if namespace not in self.server.contents.get(catalog_id, {}):
            raise CatalogObjectNotFoundError(f"Namespace {'.'.join(namespace)} does not exist")
        self._require(Access.WRITE, catalog_id, namespace)
        if self._exists(catalog_id, namespace, name):
            raise ConflictError(f"{name} already exists")
        self.server.owners[catalog_id, namespace, name] = self.subject

    def _find(self, catalog_id: UUID, namespace: Namespace, name: str) -> None:
        self._require(Access.READ, catalog_id, namespace, name)
        if not self._exists(catalog_id, namespace, name):
            raise CatalogObjectNotFoundError(f"{name} does not exist")

    def _exists(self, catalog_id: UUID, namespace: Namespace, name: str) -> bool:
        tables = self.server.contents.get(catalog_id, {}).get(namespace, {})
        return name in tables or name in self.server.views.get((catalog_id, namespace), set())

    def _require(
        self, needed: Access, catalog_id: UUID, namespace: Namespace = (), name: str | None = None
    ) -> None:
        self.server._check()
        access = self.server.access(self.subject, catalog_id, namespace, name)
        what = ".".join([*namespace, *([name] if name else [])]) or str(catalog_id)
        if access is None:
            raise CatalogObjectNotFoundError(f"{what} does not exist")
        if needed is Access.WRITE and access is Access.READ:
            raise AccessRefusedError(f"{self.subject} may only read {what}")


class FakeObjectStorage:
    """In-memory ObjectStorage. Set `fail = True` to simulate unreachable storage."""

    def __init__(self) -> None:
        self.buckets: set[str] = set()
        self.fail = False
        # The (bucket, prefix, lifetime) of every keys_for call.
        self.keys: list[tuple[str, str, timedelta]] = []
        # The files of tables, by location.
        self.files: dict[str, bytes] = {}

    async def create_bucket(self, name: str) -> None:
        self._check()
        self.buckets.add(name)

    async def delete_bucket(self, name: str) -> None:
        self._check()
        self.buckets.discard(name)

    async def keys_for(self, bucket: str, prefix: str, lifetime: timedelta) -> StorageKeys:
        self._check()
        self.keys.append((bucket, prefix, lifetime))
        return StorageKeys(
            access_key=f"temporary-{len(self.keys)}",
            secret_key="temporary-secret",
            session_token="temporary-session",
            expires_at=datetime.now(UTC) + lifetime,
        )

    async def read_file(self, location: str) -> bytes:
        await self.check_files([location])
        return self.files[location]

    async def check_files(self, locations: Sequence[str]) -> None:
        self._check()
        for location in locations:
            if location not in self.files:
                raise StoredFileError(location, "is missing")

    def _check(self) -> None:
        if self.fail:
            raise ObjectStorageUnreachableError("Object storage is unreachable")


class FakeRunOutputStorage:
    """In-memory RunOutputStorage: outputs by (target id, run id)."""

    def __init__(self) -> None:
        self.outputs: dict[tuple[UUID, UUID], bytes] = {}
        self.prepared = False

    async def prepare(self) -> None:
        self.prepared = True

    async def put(self, target_id: UUID, run_id: UUID, body: bytes) -> None:
        self.outputs[target_id, run_id] = body

    async def get(self, target_id: UUID, run_id: UUID) -> bytes:
        try:
            return self.outputs[target_id, run_id]
        except KeyError:
            raise RunOutputNotFoundError("The run kept no output") from None

    async def delete_target(self, target_id: UUID) -> None:
        for key in [key for key in self.outputs if key[0] == target_id]:
            del self.outputs[key]


# Small, so that tests upload files of several parts.
UPLOAD_LIMITS = UploadLimits(max_file_size=100, part_size=10, max_uploads=2)
WORKSPACE_LIMITS = WorkspaceLimits(max_file_size=2000, max_size=3000, max_per_member=3)


class FakeVolumeStorage:
    """In-memory VolumeStorage: objects by (bucket, key), keys built as the real one builds
    them. Set `fail = True` to simulate unreachable storage, `fail_part` to fail sending
    that part once, after part of it has arrived."""

    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], tuple[bytes, datetime]] = {}
        # Open uploads by id: their bucket, key and the parts received.
        self.uploads: dict[str, tuple[str, str, dict[int, bytes]]] = {}
        self.fail = False
        self.fail_part: int | None = None

    async def list(
        self, bucket: str, volume_id: UUID, folder: str, cursor: str | None, limit: int
    ) -> VolumeListing:
        self._check()
        root, prefix = object_key(volume_id, ""), object_key(volume_id, folder)
        found: dict[str, VolumeEntry] = {}
        for (in_bucket, key), _ in self.objects.items():
            if in_bucket != bucket or not key.startswith(prefix) or key == prefix:
                continue
            rest = key.removeprefix(prefix)
            if "/" in rest:
                path = folder + rest.split("/", 1)[0] + "/"
                found[path] = VolumeEntry(path=path, folder=True)
            else:
                found[key.removeprefix(root)] = self._entry(bucket, key, root)
        entries = [found[path] for path in sorted(found)]
        start = int(cursor or 0)
        end = start + limit
        return VolumeListing(entries[start:end], str(end) if end < len(entries) else None)

    async def head(self, bucket: str, volume_id: UUID, path: str) -> VolumeEntry:
        self._check()
        key = self._existing(bucket, volume_id, path)
        return self._entry(bucket, key, object_key(volume_id, ""))

    async def download(
        self, bucket: str, volume_id: UUID, path: str, byte_range: str | None
    ) -> VolumeDownload:
        self._check()
        key = self._existing(bucket, volume_id, path)
        data, modified_at = self.objects[(bucket, key)]
        start, end, content_range = 0, len(data), None
        if byte_range is not None:
            first, last = byte_range.removeprefix("bytes=").split("-")
            if first:
                start, end = int(first), min(len(data), int(last) + 1 if last else len(data))
            else:
                start = max(0, len(data) - int(last))
            if start >= len(data):
                raise VolumeRangeError("The range starts past the end of the file")
            content_range = f"bytes {start}-{end - 1}/{len(data)}"

        async def body() -> AsyncIterator[bytes]:
            yield data[start:end]

        etag = hashlib.md5(data, usedforsecurity=False).hexdigest()
        return VolumeDownload(body(), end - start, content_range, etag, modified_at)

    async def write(self, bucket: str, volume_id: UUID, path: str, data: bytes) -> VolumeEntry:
        """Test-only seeding helper; not part of the production VolumeStorage port."""
        self._check()
        self.objects[(bucket, object_key(volume_id, path))] = (data, datetime.now(UTC))
        return await self.head(bucket, volume_id, path)

    async def delete_file(self, bucket: str, volume_id: UUID, path: str) -> None:
        self._check()
        del self.objects[(bucket, self._existing(bucket, volume_id, path))]

    async def delete_folder(self, bucket: str, volume_id: UUID, folder: str) -> int:
        self._check()
        prefix = object_key(volume_id, folder)
        doomed = [k for k in self.objects if k[0] == bucket and k[1].startswith(prefix)]
        for found in doomed:
            del self.objects[found]
        return len(doomed)

    async def start_upload(self, bucket: str, volume_id: UUID, path: str) -> str:
        self._check()
        upload_id = f"upload-{len(self.uploads) + 1}-{path}"
        self.uploads[upload_id] = (bucket, object_key(volume_id, path), {})
        return upload_id

    async def send_part(
        self,
        bucket: str,
        volume_id: UUID,
        path: str,
        upload_id: str,
        number: int,
        length: int,
        body: AsyncIterator[bytes],
    ) -> None:
        self._check()
        parts = self._upload(upload_id)[2]
        data = b""
        async for chunk in body:
            data += chunk
            if self.fail_part == number:
                self.fail_part = None
                raise ObjectStorageUnreachableError("Object storage is unreachable")
        if len(data) != length:
            raise InvalidRequestError(f"Part {number} is not {length} bytes long")
        parts[number] = data

    async def list_parts(
        self, bucket: str, volume_id: UUID, path: str, upload_id: str
    ) -> Sequence[VolumePart]:
        self._check()
        parts = self._upload(upload_id)[2]
        return [VolumePart(number, len(parts[number])) for number in sorted(parts)]

    async def complete_upload(
        self, bucket: str, volume_id: UUID, path: str, upload_id: str
    ) -> VolumeEntry:
        self._check()
        in_bucket, key, parts = self.uploads.pop(upload_id)
        data = b"".join(parts[number] for number in sorted(parts))
        self.objects[(in_bucket, key)] = (data, datetime.now(UTC))
        return await self.head(bucket, volume_id, path)

    async def abort_upload(self, bucket: str, volume_id: UUID, path: str, upload_id: str) -> None:
        self._check()
        self.uploads.pop(upload_id, None)

    def keys(self) -> Sequence[str]:
        return sorted(key for _, key in self.objects)

    def _upload(self, upload_id: str) -> tuple[str, str, dict[int, bytes]]:
        if upload_id not in self.uploads:
            raise VolumeUploadNotFoundError("The upload is gone")
        return self.uploads[upload_id]

    def _existing(self, bucket: str, volume_id: UUID, path: str) -> str:
        key = object_key(volume_id, path)
        if (bucket, key) not in self.objects:
            raise VolumeObjectNotFoundError(f"No file at '{path}'")
        return key

    def _entry(self, bucket: str, key: str, root: str) -> VolumeEntry:
        data, modified_at = self.objects[(bucket, key)]
        etag = hashlib.md5(data, usedforsecurity=False).hexdigest()
        path = key.removeprefix(root)
        return VolumeEntry(path, False, len(data), modified_at, etag)

    def _check(self) -> None:
        if self.fail:
            raise ObjectStorageUnreachableError("Object storage is unreachable")


class FakeQueryEngine:
    """QueryEngine that keeps every run it gets and answers with `result`.

    First reads the tables and views the query names, signed in to `catalog_server` as the
    run's subject: the query fails when one is missing or refused, as on the real one.
    Set `error` to an exception to make runs fail with it.
    """

    def __init__(self, catalog_server: FakeCatalogServer) -> None:
        self.catalog_server = catalog_server
        self.runs: list[tuple[list[QueryCatalog], str, int]] = []
        # The arguments, and the subject, of each run, in the same order.
        self.args: list[dict[str, QueryArg]] = []
        self.subjects: list[ProjectSubject] = []
        self.result = QueryResult(columns=[ResultColumn("one", "int")], rows=[[1]], truncated=False)
        self.error: Exception | None = None

    async def run(
        self,
        subject: ProjectSubject,
        catalogs: Sequence[QueryCatalog],
        sql: str,
        max_rows: int,
        args: Mapping[str, QueryArg] | None = None,
    ) -> QueryResult:
        self.runs.append((list(catalogs), sql, max_rows))
        self.args.append(dict(args or {}))
        self.subjects.append(subject)
        if self.error is not None:
            raise self.error
        signed_in = self.catalog_server.signed_in(subject)
        ids = {catalog.name.lower(): catalog.catalog_id for catalog in catalogs}
        for table in sqlglot.parse_one(sql, read="spark").find_all(exp.Table):
            parts = [part.name for part in table.parts]
            # A CTE (orders), or files of a volume (binaryFile.`volume://…`): not a table.
            if len(parts) < 3:
                continue
            catalog, *namespace, name = parts
            catalog_id = ids[catalog.lower()]
            try:
                signed_in.read(catalog_id, tuple(namespace), name)
            except CatalogObjectNotFoundError:
                if not self.catalog_server.opens(str(subject), catalog_id):
                    raise UnknownCatalogError(catalog) from None
                raise TableNotFoundError(".".join(parts)) from None
            except CatalogServerError as exc:
                raise QueryFailedError(str(exc)) from None
        return self.result


@dataclass(frozen=True)
class Login:
    """What a fake probe was called with: a connection's settings, and its secret."""

    settings: Any
    secret: str | None = field(repr=False)


class FakeProbe(Probe[Any]):
    """A connector's probe that keeps every login it gets.

    Set `error` to a message to make it fail as an unreachable system would.
    """

    def __init__(self) -> None:
        self.logins: list[Login] = []
        self.error: str | None = None

    async def check(self, settings: Any, secret: str | None) -> None:
        self._connect(settings, secret)

    def _connect(self, settings: Any, secret: str | None) -> None:
        self.logins.append(Login(settings, secret))
        if self.error is not None:
            raise SourceError(self.error)


class FakePostgresProbe(FakeProbe):
    """Lists `tables`, in the public schema only."""

    def __init__(self) -> None:
        super().__init__()
        self.tables = [
            SourceObject(
                name="orders",
                columns=[
                    SourceColumn("id", "bigint", nullable=False),
                    SourceColumn("total", "numeric(12,2)", nullable=True),
                ],
                primary_key=["id"],
            )
        ]

    async def list_objects(
        self, settings: Any, secret: str | None, scope: str
    ) -> list[SourceObject]:
        self._connect(settings, secret)
        return self.tables if scope == "public" else []


class FakeRestApiProbe(FakeProbe):
    """Answers a sample with `rows`. A child resource needs its parent, as the real one says."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[dict[str, Any]] = [{"id": 1, "total": 9.5}]

    async def sample(self, settings: Any, secret: str | None, resource: Any, parent: Any) -> Sample:
        self._connect(settings, secret)
        if resource.parent is not None and parent is None:
            raise RequestError(f"Resource {resource.name} needs its parent: send it as the parent")
        return Sample(
            url=f"{settings.base_url}/{resource.path}",
            data_selector=resource.data_selector,
            rows=self.rows,
            row_count=len(self.rows),
        )


class FakeClientDocuments:
    """The web, as far as Client ID Metadata Documents go: URL → what it serves."""

    def __init__(self) -> None:
        self.documents: dict[str, Any] = {}
        self.fetches = 0
        self.transport = httpx.MockTransport(self._handle)

    def publish(self, client_id: str, **metadata: Any) -> None:
        self.documents[client_id] = {"client_id": client_id, **metadata}

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        document = self.documents.get(str(request.url))
        if document is None:
            return httpx.Response(404)
        return httpx.Response(200, json=document)


INTERNAL_TOKEN = "test-internal-token"


class FakeOrchestrator:
    """Does what the orchestrator does to runs, on the test's session and through the
    internal API: claims them, asks for their spec, writes logs and finishes them."""

    def __init__(self, session: AsyncSession, client: httpx.AsyncClient) -> None:
        self.session = session
        self.client = client

    async def claim(self, run_id: str | UUID) -> None:
        await self._update(
            run_id,
            status=RunStatus.RUNNING,
            worker_id="test-worker",
            started_at=func.now(),
            lease_expires_at=func.now() + timedelta(minutes=1),
        )

    async def spec(self, run_id: str | UUID, token: str | None = INTERNAL_TOKEN) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
        return await self.client.post(f"/internal/v1/runs/{run_id}/spec", headers=headers)

    async def claimed_spec(self, run_id: str | UUID) -> dict[str, Any]:
        """Claims the run and returns its spec, which must be there."""
        await self.claim(run_id)
        response = await self.spec(run_id)
        assert response.status_code == 200, response.text
        return response.json()

    async def log(self, run_id: str | UUID, *chunks: str) -> None:
        for seq, chunk in enumerate(chunks, start=1):
            self.session.add(RunLog(run_id=UUID(str(run_id)), seq=seq, text=chunk))
        await self.session.commit()

    async def finish(self, run_id: str | UUID, status: RunStatus, **fields: Any) -> None:
        await self._update(run_id, status=status, finished_at=func.now(), **fields)

    async def _update(self, run_id: str | UUID, **values: Any) -> None:
        await self.session.execute(update(Run).where(Run.id == UUID(str(run_id))).values(**values))
        await self.session.commit()


RUN_ENVIRONMENT = RunEnvironment(
    catalog_uri="http://lakekeeper.test/catalog",
    storage_endpoint="http://s3.test:9000",
    storage_region="us-east-1",
    volume_signer_uri="http://control-plane.test/volume-signer",
    run_output_uri="http://control-plane.test/run-outputs/v1/output",
)
S3_ACCESS_KEY = "test-access-key"
S3_SECRET_KEY = "test-secret-key"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def catalog_server() -> FakeCatalogServer:
    return FakeCatalogServer()


@pytest.fixture
def object_storage() -> FakeObjectStorage:
    return FakeObjectStorage()


@pytest.fixture
def volume_storage() -> FakeVolumeStorage:
    return FakeVolumeStorage()


@pytest.fixture
def run_outputs() -> FakeRunOutputStorage:
    return FakeRunOutputStorage()


@pytest.fixture
def query_engine(catalog_server: FakeCatalogServer) -> FakeQueryEngine:
    return FakeQueryEngine(catalog_server)


@pytest.fixture
def postgres_probe() -> FakePostgresProbe:
    return FakePostgresProbe()


@pytest.fixture
def rest_api_probe() -> FakeRestApiProbe:
    return FakeRestApiProbe()


@pytest.fixture
def secret_box() -> SecretBox:
    return SecretBox("a-test-key-that-is-long-enough-to-use")


# The server of tests/compose.yaml, unless another is named. Never the one of .env.
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://ternakdata:test-password@127.0.0.1:25432/ternakdata",
)


@pytest.fixture(scope="session")
def test_database() -> Generator[str]:
    """The address of a database made for this test process, and dropped after.

    A database and not a schema: the control plane's advisory locks are per database, and a
    test holds them until it ends, so processes that share one would wait for each other.
    """
    server = make_url(TEST_DATABASE_URL)
    name = f"test_{uuid4().hex}"
    database = server.set(database=name)

    async def on_server(statement: str) -> None:
        engine = create_async_engine(server, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with engine.connect() as connection:
            await connection.execute(text(statement))
        await engine.dispose()

    async def create_tables() -> None:
        engine = create_async_engine(database, poolclass=NullPool)
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        await engine.dispose()

    try:
        asyncio.run(on_server(f"CREATE DATABASE {name}"))
    except OSError as error:
        pytest.fail(
            f"No PostgreSQL for the tests at {server.host}:{server.port} ({error}). Start it "
            "with: docker compose -f control-plane/tests/compose.yaml up -d --wait",
            pytrace=False,
        )
    try:
        asyncio.run(create_tables())
        yield database.render_as_string(hide_password=False)
    finally:
        asyncio.run(on_server(f"DROP DATABASE {name} WITH (FORCE)"))


@pytest.fixture
async def session(test_database: str) -> AsyncGenerator[AsyncSession]:
    """A session on the test database whose changes are rolled back after each test.

    Everything runs inside one outer transaction. join_transaction_mode turns the
    service's commit()/rollback() into savepoints, so the code under test behaves as
    usual while nothing is left behind.
    """
    # NullPool: no connection outlives the test's event loop.
    engine = create_async_engine(test_database, poolclass=NullPool)
    async with engine.connect() as connection:
        transaction = await connection.begin()
        session = AsyncSession(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        )
        try:
            yield session
        finally:
            await session.close()
            await transaction.rollback()
    await engine.dispose()


ISSUER_URL = "http://control-plane.test"


@pytest.fixture
async def issuer(session: AsyncSession, secret_box: SecretBox) -> Issuer:
    """The issuer, with its keys in the test's database."""
    keys = KeyRing(lambda: nullcontext(session), secret_box)
    await keys.refresh()
    return Issuer(ISSUER_URL, keys)


@pytest.fixture
def client_documents() -> FakeClientDocuments:
    return FakeClientDocuments()


@pytest.fixture
def principal() -> Principal:
    """Who the services act for in service tests: the local user, who may do everything."""
    return LOCAL_PRINCIPAL


@pytest.fixture
def applier(session: AsyncSession, catalog_server: FakeCatalogServer) -> AccessApplier:
    """What applies changes of people and grants to the catalog server, without a login."""
    return AccessApplier(session, catalog_server, login_enabled=False)


@pytest.fixture
def authenticator() -> Authenticator:
    """Authentication off. Tests of login override this with one using a fake IdP."""
    return Authenticator(None, timedelta(hours=1))


@pytest.fixture
def runtime(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    object_storage: FakeObjectStorage,
    volume_storage: FakeVolumeStorage,
    run_outputs: FakeRunOutputStorage,
    query_engine: FakeQueryEngine,
    postgres_probe: FakePostgresProbe,
    rest_api_probe: FakeRestApiProbe,
    secret_box: SecretBox,
    issuer: Issuer,
    authenticator: Authenticator,
    client_documents: FakeClientDocuments,
) -> Runtime:
    return Runtime(
        open_db=lambda: nullcontext(session),
        authenticator=authenticator,
        secret_box=secret_box,
        issuer=issuer,
        catalog_server=catalog_server,
        object_storage=object_storage,
        volume_storage=volume_storage,
        volume_signer=VolumeSigner(
            RUN_ENVIRONMENT.storage_endpoint,
            RUN_ENVIRONMENT.storage_region,
            S3_ACCESS_KEY,
            S3_SECRET_KEY,
            issuer,
        ),
        upload_limits=UPLOAD_LIMITS,
        workspace_limits=WORKSPACE_LIMITS,
        query_engine=query_engine,
        probes={"postgres": postgres_probe, "rest_api": rest_api_probe},
        run_environment=RUN_ENVIRONMENT,
        run_outputs=run_outputs,
        clients=ClientResolver(
            httpx.AsyncClient(transport=client_documents.transport), allow_private=True
        ),
        version="sha-0123abc",
        internal_token=INTERNAL_TOKEN,
    )


@pytest.fixture
def app(authenticator: Authenticator, runtime: Runtime) -> FastAPI:
    app = create_app(authenticator)
    app.state.runtime = runtime
    return app


@pytest.fixture
async def client(app: FastAPI) -> AsyncGenerator[httpx.AsyncClient]:
    transport = NamingTransport(app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


def grant_object(name: str) -> dict[str, Any]:
    """catalog, catalog.namespace, catalog.namespace.table or volume://catalog/namespace/volume,
    as the API takes and gives it."""
    if name.startswith("volume://"):
        catalog, namespace, volume = name.removeprefix("volume://").split("/")
        return {"catalog": catalog, "namespace": [namespace], "table": None, "volume": volume}
    catalog, *rest = name.split(".")
    namespace, table = (*rest, None, None)[:2]
    return {
        "catalog": catalog,
        "namespace": namespace and [namespace],
        "table": table,
        "volume": None,
    }


async def apply_waiting(session: AsyncSession, catalog_server: FakeCatalogServer) -> bool:
    """Tries the changes of access that wait, as the control plane does every second."""
    return await apply_changes(lambda: nullcontext(session), catalog_server, login_enabled=False)


async def give(
    client: httpx.AsyncClient,
    account: str,
    access: str,
    *objects: str,
    project: str = "/api/v1/projects/@sales",
) -> None:
    """Gives the service account, by name, the access to these objects of its project: each as
    grant_object() takes it."""
    for name in objects:
        given = await client.put(
            f"{project}/grants",
            json={
                "receiver": {"kind": "service_account", "id": f"@{account}"},
                "object": grant_object(name),
                "access": access,
            },
        )
        assert given.status_code == 200, given.text


@pytest.fixture
def orchestrator(session: AsyncSession, client: httpx.AsyncClient) -> FakeOrchestrator:
    return FakeOrchestrator(session, client)
