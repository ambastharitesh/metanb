from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class MessageFeedback(Base):
    """A user's verdict on an assistant message (Challenge & Defend).

    One row per verdict event, so the debate history is preserved: an answer can
    be approved, or disputed with a reservation/disagreement plus quick reasons
    and an optional note. Disputes drive the rebuttal flow and cache invalidation.
    """

    __tablename__ = "app_message_feedback"
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        ForeignKey("app_messages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    chat_id: Mapped[int] = mapped_column(nullable=False, index=True)

    # "approved" | "reservation" | "disagree"
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    reasons: Mapped[list | None] = mapped_column(JSON, nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    round: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
