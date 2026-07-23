from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, func
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AnswerCache(Base):
    """Deterministic answer cache: one row per (locked filter scope + question).

    The same question asked again on the same applied filters replays this exact
    stored answer instead of re-running the LLM, so repeat asks are consistent
    (and free/instant). Keyed by a sha256 of the canonical filter_spec + the
    whitespace/case-normalized question -- see app.services.answer_cache.make_key.
    """

    __tablename__ = "app_answer_cache"
    # utf8mb4 so emoji/4-byte answers round-trip cleanly (DB default is utf8mb3).
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    cache_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    filter_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    # The stored answer, mirroring the assistant Message columns.
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    generated_sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    chart_spec: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model_used: Mapped[str | None] = mapped_column(Text, nullable=True)

    hit_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
