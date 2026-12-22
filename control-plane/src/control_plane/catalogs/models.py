import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# A catalog's name in Spark SQL (catalog.namespace.table) must be a plain identifier: no
# hyphens, which SQL would read as a minus sign.
SQL_NAME_PATTERN = r"^[a-z][a-z0-9_]{1,39}$"

# Names Spark already uses for its own catalogs.
RESERVED_SQL_NAMES = frozenset({"spark_catalog"})


class CatalogStatus(StrEnum):
    PROVISIONING = "provisioning"
    ACTIVE = "active"
    FAILED = "failed"


# Every catalog bucket starts with it: the control plane's RustFS user reaches only these.
BUCKET_PREFIX = "ternakdata-"


def bucket_name(catalog_id: uuid.UUID) -> str:
    """One bucket per catalog. The id keeps it unique and within S3's 63-character limit."""
    return f"{BUCKET_PREFIX}{catalog_id}"


class Catalog(Base):
    __tablename__ = "catalogs"
    __table_args__ = (
        CheckConstraint(f"sql_name ~ '{SQL_NAME_PATTERN}'", name="sql_name_format"),
        UniqueConstraint("project_id", "sql_name"),
        Index(
            "uq_catalogs_project_id_name", "project_id", text("lower(display_name)"), unique=True
        ),
        UniqueConstraint("project_id", "id"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # RESTRICT: a project with catalogs cannot be deleted.
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="RESTRICT"))
    # What SQL and paths address it by. Fixed: a query, or code, may use it.
    sql_name: Mapped[str] = mapped_column(String(40))
    display_name: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[CatalogStatus] = mapped_column(
        Enum(
            CatalogStatus,
            name="status",
            native_enum=False,
            create_constraint=True,
            length=20,
            values_callable=lambda statuses: [s.value for s in statuses],
        ),
        default=CatalogStatus.PROVISIONING,
    )
    status_message: Mapped[str | None] = mapped_column(Text)
    bucket: Mapped[str] = mapped_column(String(63), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
