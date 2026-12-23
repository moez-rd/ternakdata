import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from control_plane.catalogs.models import Catalog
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
        # For grants: a volume belongs to the catalog that its grants are on.
        UniqueConstraint("catalog_id", "id"),
        # The catalog server compares a namespace's name without case.
        Index("uq_volumes_place", "catalog_id", text("lower(namespace)"), "name", unique=True),
    )
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # CASCADE: deleting a catalog deletes its bucket, and with it every volume's files.
    catalog_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("catalogs.id", ondelete="CASCADE"))
    namespace: Mapped[str] = mapped_column(String(63))
    name: Mapped[str] = mapped_column(String(63))

    catalog: Mapped[Catalog] = relationship(lazy="joined")

    @property
    def full_name(self) -> str:
        """catalog.namespace.volume, as people name it."""
        return f"{self.catalog.sql_name}.{self.namespace}.{self.name}"

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class VolumeUpload(Base):
    """A file being uploaded in parts, bound to who started it, its volume and its path.

    The parts themselves are only in the object storage, as one multipart upload.
    """

    __tablename__ = "volume_uploads"
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    # Deleting a volume aborts its uploads first (VolumeService.delete).
    volume_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("volumes.id", ondelete="CASCADE"))
    # Relative to the volume, as volumes/paths.py checked it.
    path: Mapped[str] = mapped_column(Text)
    # Null for the local user, while authentication is off, and once its user is removed:
    # the upload then belongs to no one, and the cleanup aborts it when it expires.
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    # The object storage's id of the multipart upload.
    storage_upload_id: Mapped[str] = mapped_column(Text)
    size: Mapped[int] = mapped_column(BigInteger)
    part_size: Mapped[int] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
