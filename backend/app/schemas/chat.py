from datetime import datetime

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


class AskRequest(BaseModel):
    question: str
