import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.db import Base
from control_plane.groups.models import Group
from control_plane.ids import short_id_column
from control_plane.issuer.subjects import Access
from control_plane.users.models import User
from control_plane.volumes.models import Volume


class Grant(Base):
    """Access to an object, with all it holds: a catalog, a namespace of it, or a table, view or
    volume in one. Given to one receiver: a person, a service account or a group of the project,
    or all people. Owners and platform admins reach every catalog without one (access.py).

    A namespace or table is known by its name, so it need not exist yet. The grant does not
    follow it when it is renamed: another object that takes the name gets the grant. A volume is
    known by its id, and exists. The catalog server knows no volumes: the control plane itself
    keeps to the grants on them."""

    __tablename__ = "grants"
    __table_args__ = (
        # The receiver belongs to the project of the catalog. CASCADE: a grant goes with its
        # catalog and its group, and when its receiver leaves the project.
        ForeignKeyConstraint(
            ["project_id", "catalog_id"],
            ["catalogs.project_id", "catalogs.id"],
            ondelete="CASCADE",
        ),
        # A service account is a member of its project too.
        ForeignKeyConstraint(
            ["project_id", "user_id"],
            ["project_members.project_id", "project_members.user_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["project_id", "group_id"],
            ["groups.project_id", "groups.id"],
            ondelete="CASCADE",
        ),
        CheckConstraint(
            "num_nonnulls(user_id, group_id) = CASE WHEN all_people THEN 0 ELSE 1 END",
            name="one_receiver",
        ),
        CheckConstraint("table_name IS NULL OR namespace IS NOT NULL", name="table_in_namespace"),
        ForeignKeyConstraint(
            ["catalog_id", "volume_id"],
            ["volumes.catalog_id", "volumes.id"],
            ondelete="CASCADE",
        ),
        # So it is never taken for a grant on the whole catalog, on the catalog server.
        CheckConstraint(
            "volume_id IS NULL OR (namespace IS NULL AND applied_to IS NULL)",
            name="volume_by_id",
        ),
        # One receiver has at most one grant on an object.
        UniqueConstraint(
            "catalog_id",
            "user_id",
            "group_id",
            "namespace",
            "table_name",
            "volume_id",
            name="uq_grants_receiver_object",
            postgresql_nulls_not_distinct=True,
        ),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    short_id: Mapped[str] = short_id_column()
    project_id: Mapped[uuid.UUID] = mapped_column(index=True)
    # The built-in group: every person of the project, never a service account. Who is in it
    # follows from the project's members, so nothing keeps it.
    all_people: Mapped[bool] = mapped_column(default=False)
    # The person or service account, or the group that owners made; both None for all people.
    user_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    group_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    catalog_id: Mapped[uuid.UUID]
    # The namespace's levels joined by dots, which no level holds, and the table's or view's
    # name. In lowercase: the catalog server compares names without case. None: all of the
    # catalog, or of the namespace; or it is on a volume.
    namespace: Mapped[str | None] = mapped_column(Text)
    table_name: Mapped[str | None] = mapped_column(Text)
    volume_id: Mapped[uuid.UUID | None]
    # The object that has the access on the catalog server (CatalogServer.find_object). None
    # while nothing has the name.
    applied_to: Mapped[str | None] = mapped_column(Text)
    # Whether the catalog server has the access it gives now.
    applied: Mapped[bool] = mapped_column(default=False)
    access: Mapped[Access] = mapped_column(
        Enum(
            Access,
            name="access",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda accesses: [a.value for a in accesses],
        )
    )
    # Who gave the access it has now, and when. None once that user is removed, or if
    # authentication was off.
    given_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    catalog: Mapped[Catalog] = relationship(lazy="joined")
    volume: Mapped[Volume | None] = relationship(
        primaryjoin=lambda: Volume.id == Grant.volume_id,
        foreign_keys=lambda: Grant.volume_id,
        viewonly=True,
        lazy="joined",
    )
    user: Mapped[User | None] = relationship(
        primaryjoin=lambda: User.id == Grant.user_id,
        foreign_keys=lambda: Grant.user_id,
        viewonly=True,
        lazy="joined",
    )
    group: Mapped[Group | None] = relationship(
        primaryjoin=lambda: Group.id == Grant.group_id,
        foreign_keys=lambda: Grant.group_id,
        viewonly=True,
        lazy="joined",
    )
    given_by: Mapped[User | None] = relationship(
        foreign_keys=lambda: Grant.given_by_id, lazy="joined"
    )

    @property
    def receiver(self) -> User | Group | None:
        """None: all people."""
        return self.user or self.group


class CheckedObject(Base):
    """A namespace, table or view that gives its creator no access any more, by its place on
    the catalog server (CatalogServer.find_object). Only making an object gives that access,
    so one check is enough."""

    __tablename__ = "checked_objects"

    catalog_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("catalogs.id", ondelete="CASCADE"), primary_key=True
    )
    place: Mapped[str] = mapped_column(Text, primary_key=True)


class AccessChange(Base):
    """A change of people, groups or grants that the catalog server does not have yet. It is
    saved with the change, and goes once it is applied (applier.py). It says where to look, not
    what to give: applying brings those places in line with the rows of that moment."""

    __tablename__ = "access_changes"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # None: a change of the platform admins, who read every project.
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    # Whether the people of the project, or its owners, changed.
    members: Mapped[bool] = mapped_column(default=False)
    # The groups whose members changed, and those that were deleted.
    groups: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list)
    # What the changed grants are on: [catalog id, namespace, table, place it was applied to].
    objects: Mapped[list[list[str | None]]] = mapped_column(JSONB, default=list)
    # Whether to make the namespace in `objects`, which write was given on.
    make_namespace: Mapped[bool] = mapped_column(default=False)
    # Subjects that lose everything, also what they own: those of who left, and the writing one
    # of who may write less. They get back what they have by then.
    forget: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    # Who loses access by it, and gets no new token until it is applied (losses.py).
    losing: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list)
    # Groups that lose access by it. `losing` has their members of that moment; whoever joins one
    # later would find there what it lost.
    groups_lose: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list)
    all_people_lose: Mapped[bool] = mapped_column(default=False)
    # Whether the catalog server failed or refused it. Until then its first try goes on.
    failed: Mapped[bool] = mapped_column(default=False)
