from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class EmbedStatus(Base):
    """Tracks which videos' transcripts have been embedded (resumable backfill +
    nightly incremental)."""

    __tablename__ = "app_embed_status"

    video_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    n_chunks: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    embedded_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
