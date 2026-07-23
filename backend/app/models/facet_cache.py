from datetime import datetime

from sqlalchemy import DateTime, Integer, func
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class FacetCache(Base):
    """Persisted snapshot of the full facet index (single row, id=1).

    The facets are expensive cold GROUP BYs and change slowly, so we store the
    computed result here. After a restart the API serves this snapshot instantly
    and refreshes it in the background instead of blocking the first New-chat
    dialog on a ~15s recompute.
    """

    __tablename__ = "app_facet_cache"
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False, default=1)
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
