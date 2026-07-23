from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class VideoAvailability(Base):
    """Cached result of probing whether a video is playable via CloudFront.

    Keyed by video_id. `url` is the resolved, verified playable URL (the base +
    video_path, with a .mov/.MOV source rewritten to its transcoded .mp4). When
    `available` is False the video isn't present in the output bucket and no
    "View" option should be offered.
    """

    __tablename__ = "app_video_availability"
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    video_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
