"""Structured attribute extraction from shopper video transcripts (option 1).

Two tables, populated by one cheap LLM pass per video:

- `app_video_extractions`: one row per video holding the *single-valued*
  classifications (purchase outcome, sentiment, mission, …) plus the raw model
  output for audit/reprocessing and token accounting. Also serves as the
  resumable-backfill status table (a row exists once a video is processed).
- `app_video_entities`: the *multi-valued* extractions in long/EAV form — one
  row per (video, mention): brands, products, prices, drivers, barriers, etc.
  New attribute types are just new `attr_type` values; no schema change.

These are written to the app DB (read/write). The source `metavideos`/view is
never modified, so human-coded columns stay authoritative; extracted values
(e.g. shopping_mission, retailers) live here and only fill gaps.
"""
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.mysql import JSON
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class VideoExtraction(Base):
    __tablename__ = "app_video_extractions"
    __table_args__ = {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"}

    video_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)

    # Processing metadata (this table doubles as the resumable-backfill status).
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ok")  # ok | error
    model: Mapped[str] = mapped_column(String(64), nullable=False)
    version: Mapped[str] = mapped_column(String(16), nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # Single-valued classifications (fast to filter / group by).
    purchase_outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    purchase_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    brand_loyalty: Mapped[str | None] = mapped_column(String(32), nullable=True)
    label_choice: Mapped[str | None] = mapped_column(String(32), nullable=True)
    overall_sentiment: Mapped[str | None] = mapped_column(String(32), nullable=True)
    price_sensitivity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    health_consciousness: Mapped[str | None] = mapped_column(String(32), nullable=True)
    shopping_mission: Mapped[str | None] = mapped_column(String(32), nullable=True)
    store_zone: Mapped[str | None] = mapped_column(String(96), nullable=True)
    new_product_interest: Mapped[str | None] = mapped_column(String(16), nullable=True)

    # Full model output, for audit + cheap re-derivation without re-calling the LLM.
    raw: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    extracted_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )


class VideoEntity(Base):
    __tablename__ = "app_video_entities"
    __table_args__ = (
        Index("ix_entity_video", "video_id"),
        Index("ix_entity_type_value", "attr_type", "value"),
        # Covering index for scoped attribute rollups (join on video_id, filter
        # attr_type, group/count value) used by the chat engine. Keeps queries like
        # "top brands, one per person" sub-second over ~2M rows.
        Index("ix_entity_vid_type_val", "video_id", "attr_type", "value", mysql_length={"value": 64}),
        {"mysql_charset": "utf8mb4", "mysql_collate": "utf8mb4_unicode_ci"},
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    video_id: Mapped[int] = mapped_column(
        ForeignKey("app_video_extractions.video_id", ondelete="CASCADE"),
        nullable=False,
    )
    # e.g. brand, product, retailer, price, flavor, promotion, occasion,
    #      purchase_driver, purchase_barrier, decision_criterion, attribute_valued, emotion
    attr_type: Mapped[str] = mapped_column(String(32), nullable=False)
    value: Mapped[str] = mapped_column(String(255), nullable=False)
    # Optional qualifier: for brands/products -> purchased|considered|rejected|...;
    # for prices -> the product it applies to; otherwise NULL.
    role: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
