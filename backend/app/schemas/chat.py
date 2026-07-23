from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.common import FilterSpec


class ChatCreate(BaseModel):
    title: str | None = None
    filter_spec: FilterSpec = FilterSpec()


class ChatUpdate(BaseModel):
    title: str


class ChatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    project_id: int
    created_by: int
    title: str
    filter_spec: dict
    created_at: datetime
    updated_at: datetime


class MessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    chat_id: int
    role: str
    content: str
    generated_sql: str | None = None
    result_snapshot: dict | None = None
    chart_spec: dict | None = None
    model_used: str | None = None
    error: str | None = None
    created_at: datetime
    # Challenge & Defend metadata.
    kind: str | None = None
    parent_id: int | None = None
    # Latest verdict recorded against this message (approved|reservation|disagree).
    feedback_verdict: str | None = None


class AskRequest(BaseModel):
    question: str
    # Retrieval depth for qualitative questions (no effect on pure SQL answers).
    mode: Literal["light", "medium", "deep"] = "medium"


class FeedbackRequest(BaseModel):
    """Record a user's verdict on an assistant message."""

    verdict: Literal["approved", "reservation", "disagree"]
    reasons: list[str] = []
    note: str | None = None


class ChallengeRequest(BaseModel):
    """Dispute an assistant answer and stream a defense or a corrected answer."""

    verdict: Literal["reservation", "disagree"] = "disagree"
    reasons: list[str] = []
    note: str | None = None
    mode: Literal["light", "medium", "deep"] = "medium"
