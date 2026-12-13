import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# A volume is named like a table: catalog.namespace.volume.
NAME_PATTERN = r"^[a-z_][a-z0-9_]{0,62}$"
# As ternakdata_connectors.types.Identifier, which ingestions use for namespaces.
NAMESPACE_PATTERN = r"^[A-Za-z_][A-Za-z0-9_]{0,62}$"


class Volume(Base):
    """A folder of files in a namespace, beside its tables.

    Its files live in the catalog's bucket under `volumes/<id>/`, so a rename moves none.
    """

    __tablename__ = "volumes"
    __table_args__ = (
        CheckConstraint(f"name ~ '{NAME_PATTERN}'", name="name_format"),
        CheckConstraint(f"namespace ~ '{NAMESPACE_PATTERN}'", name="namespace_format"),
        UniqueConstraint("catalog_id", "namespace", "name"),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: deleting a catalog deletes its bucket, and with it every volume's files.
    catalog_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogs.id", ondelete="CASCADE"))
    namespace: Mapped[str] = mapped_column(String(63))
    name: Mapped[str] = mapped_column(String(63))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
