import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Enum, ForeignKey, ForeignKeyConstraint, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
from control_plane.db import Base
from control_plane.ids import short_id_column
from control_plane.issuer.subjects import Access
from control_plane.users.models import User


class ReceiverKind(StrEnum):
    # The built-in group: every person of the project, never a service account. Who is in it
    # follows from the project's members, so nothing keeps it.
    ALL_PEOPLE = "all_people"


class Grant(Base):
    """Access to a catalog, given to people of its project. Owners and platform admins reach
    every catalog without one (access.py)."""

    __tablename__ = "grants"
    __table_args__ = (
        # The receiver belongs to the project of the catalog. CASCADE: it goes with the catalog.
        ForeignKeyConstraint(
            ["project_id", "catalog_id"],
            ["catalogs.project_id", "catalogs.id"],
            ondelete="CASCADE",
        ),
        # One receiver has at most one grant on an object.
        UniqueConstraint("catalog_id", "receiver"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    short_id: Mapped[str] = short_id_column()
    project_id: Mapped[uuid.UUID] = mapped_column(index=True)
    receiver: Mapped[ReceiverKind] = mapped_column(
        Enum(
            ReceiverKind,
            name="receiver",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda kinds: [k.value for k in kinds],
        )
    )
    catalog_id: Mapped[uuid.UUID]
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
    # None once that user is removed, or if authentication was off.
    given_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    given_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    catalog: Mapped[Catalog] = relationship(lazy="joined")
    given_by: Mapped[User | None] = relationship(lazy="joined")
