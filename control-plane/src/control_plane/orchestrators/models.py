from datetime import datetime, timedelta

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from control_plane.db import Base

# An orchestrator says it is still there every 10 seconds; one not seen for this long is
# gone. It may have stopped without a word: it died, or lost the database.
SEEN_WITHIN = timedelta(seconds=30)


class Orchestrator(Base):
    """An orchestrator that is running, or was. The orchestrators keep this table: one
    adds itself when it starts, says it is still there while it runs, and removes itself
    when it stops."""

    __tablename__ = "orchestrators"

    # As on the runs it holds (runs.worker_id).
    worker_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    max_concurrent_runs: Mapped[int] = mapped_column(Integer)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
