"""Applying people and grants to the catalog server, against the in-memory one."""

import logging
from contextlib import nullcontext

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from control_plane.catalogs.models import Catalog, CatalogStatus
from control_plane.grants.applier import AccessApplier, keep_reapplying, reapply
from control_plane.grants.models import Grant
from control_plane.issuer.subjects import (
    Access,
    ProjectSubject,
    all_people,
    owners,
)
from control_plane.members.models import ProjectMember, ProjectRole
from control_plane.ports import CatalogServerError
from control_plane.projects.models import Project, ProjectStatus
from control_plane.users.models import User
from tests.conftest import FakeCatalogServer

pytestmark = pytest.mark.anyio


class Sales:
    """Project Sales as PostgreSQL has it: Olivia owns it, Max is a member who has not logged
    in, etl and reader its service accounts, and Ada a platform admin outside of it. All people
    read catalog prod, and not payroll, which Max and reader read and etl writes. The catalog
    server has the project and the catalogs only."""

    def __init__(self) -> None:
        self.project = Project(display_name="Sales", status=ProjectStatus.ACTIVE)
        self.olivia = User(email="olivia@example.com", issuer="idp", subject="1")
        self.max = User(email="max@example.com")
        self.ada = User(email="ada@example.com", is_platform_admin=True)
        self.nina = User(email="nina@example.com")

    async def save(self, session: AsyncSession, catalog_server: FakeCatalogServer) -> None:
        session.add_all([self.project, self.olivia, self.max, self.ada, self.nina])
        await session.flush()
        project_id = self.project.id
        self.etl = User(name="etl", project_id=project_id)
        self.reader = User(name="reader", project_id=project_id)
        self.prod, self.payroll, self.failed = (
            Catalog(
                project_id=project_id,
                sql_name=name,
                display_name=name,
                bucket=f"bucket-{name}",
                status=status,
            )
            for name, status in (
                ("prod", CatalogStatus.ACTIVE),
                ("payroll", CatalogStatus.ACTIVE),
                ("failed", CatalogStatus.FAILED),
            )
        )
        session.add_all([self.etl, self.reader, self.prod, self.payroll, self.failed])
        await session.flush()
        for user, role in (
            (self.olivia, ProjectRole.OWNER),
            (self.max, ProjectRole.MEMBER),
            (self.etl, ProjectRole.MEMBER),
            (self.reader, ProjectRole.MEMBER),
        ):
            session.add(ProjectMember(project_id=project_id, user_id=user.id, role=role))
        await session.flush()
        for catalog, user, access in (
            (self.prod, None, Access.READ),
            (self.failed, None, Access.READ),
            (self.payroll, self.max, Access.READ),
            (self.payroll, self.reader, Access.READ),
            (self.payroll, self.etl, Access.WRITE),
        ):
            session.add(
                Grant(
                    project_id=project_id,
                    all_people=user is None,
                    user_id=user.id if user else None,
                    catalog_id=catalog.id,
                    access=access,
                )
            )
        await session.commit()
        catalog_server.projects = {project_id: "sales"}
        catalog_server.catalogs = {self.prod.id: "b1", self.payroll.id: "b2"}

    def readers(self, *users: User | None) -> frozenset[ProjectSubject]:
        """The read subjects of these people. None: the local user."""
        return frozenset(
            ProjectSubject(self.project.id, user.id if user else None, Access.READ)
            for user in users
        )

    def account(self, user: User, access: Access) -> ProjectSubject:
        return ProjectSubject(self.project.id, user.id, access, is_service_account=True)


@pytest.fixture
async def sales(session: AsyncSession, catalog_server: FakeCatalogServer) -> Sales:
    sales = Sales()
    await sales.save(session, catalog_server)
    return sales


@pytest.mark.parametrize("login_enabled", [True, False])
async def test_reapply_makes_the_catalog_server_match(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales, login_enabled: bool
) -> None:
    people, managers = all_people(sales.project.id), owners(sales.project.id)
    # What should not be there: someone who left, an old grant, a former platform admin. And
    # the control plane, an operator that is no admin of Ternakdata.
    catalog_server.role_members[people] = sales.readers(sales.nina)
    catalog_server.role_members[managers] = sales.readers(sales.max, None)
    catalog_server.role_access[sales.payroll.id, people] = Access.READ
    catalog_server.subject_access = {
        (sales.prod.id, sales.account(sales.etl, Access.WRITE)): Access.WRITE,
        (sales.payroll.id, sales.account(sales.reader, Access.WRITE)): Access.WRITE,
    }
    catalog_server.operator_subjects = {"ternakdata", f"user:{sales.nina.id}"}

    for _ in range(2):
        await reapply(lambda: nullcontext(session), catalog_server, login_enabled=login_enabled)

    # Without a login, the local user reads everything too.
    local = () if login_enabled else (None,)
    assert catalog_server.role_members == {
        people: sales.readers(sales.olivia, sales.max),
        managers: sales.readers(sales.olivia, sales.ada, *local),
    }
    assert catalog_server.role_access == {
        (sales.prod.id, people): Access.READ,
        (sales.prod.id, managers): Access.READ,
        (sales.payroll.id, managers): Access.READ,
    }
    assert catalog_server.operator_subjects == {"ternakdata", f"user:{sales.ada.id}"}
    (max_,) = sales.readers(sales.max)
    # Runs sign in as the subject that writes, also those of an account that only reads.
    assert catalog_server.subject_access == {
        (sales.payroll.id, max_): Access.READ,
        (sales.payroll.id, sales.account(sales.reader, Access.READ)): Access.READ,
        (sales.payroll.id, sales.account(sales.reader, Access.WRITE)): Access.READ,
        (sales.payroll.id, sales.account(sales.etl, Access.READ)): Access.READ,
        (sales.payroll.id, sales.account(sales.etl, Access.WRITE)): Access.WRITE,
    }


async def test_a_project_that_is_not_there_yet_is_left_alone(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    session.add(Project(display_name="Finance", status=ProjectStatus.FAILED))
    await session.commit()

    await reapply(lambda: nullcontext(session), catalog_server, login_enabled=True)

    assert {role.project_id for role in catalog_server.role_members} == {sales.project.id}


async def test_it_is_tried_again_until_the_catalog_server_is_up(
    session: AsyncSession, catalog_server: FakeCatalogServer, sales: Sales
) -> None:
    catalog_server.fail_once_at = all_people(sales.project.id)

    await keep_reapplying(lambda: nullcontext(session), catalog_server, login_enabled=True, wait=0)

    assert (sales.prod.id, all_people(sales.project.id)) in catalog_server.role_access


async def test_a_refused_change_that_cannot_be_put_back_is_logged(
    session: AsyncSession,
    catalog_server: FakeCatalogServer,
    applier: AccessApplier,
    sales: Sales,
    caplog: pytest.LogCaptureFixture,
) -> None:
    prod, max_id = sales.prod.id, sales.max.id
    project_id = sales.project.id
    catalog_server.fail = True

    await applier.lock()
    await session.delete(await session.get_one(ProjectMember, (project_id, max_id)))
    with pytest.raises(CatalogServerError, match="Nothing was changed: "):
        await applier.commit_members(project_id)

    assert await session.get(ProjectMember, (project_id, max_id)) is not None
    (record,) = (r for r in caplog.records if r.levelno == logging.WARNING)
    assert "the next start puts it right" in record.getMessage()
    assert (prod, all_people(project_id)) not in catalog_server.role_access
