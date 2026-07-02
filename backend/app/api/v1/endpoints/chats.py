import json

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_analytics_db, get_current_user, get_db
from app.models import Message, MessageRole, User
from app.schemas.chat import (
    AskRequest,
    ChatCreate,
    ChatOut,
    ChatUpdate,
    MessageOut,
)
from app.services import chat_engine, chat_service

router = APIRouter(tags=["chats"])


@router.get("/projects/{project_id}/chats", response_model=list[ChatOut])
def list_chats(
    project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return chat_service.list_chats(db, project_id, user)


@router.post(
    "/projects/{project_id}/chats",
    response_model=ChatOut,
    status_code=status.HTTP_201_CREATED,
)
def create_chat(
    project_id: int,
    data: ChatCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_service.create_chat(db, project_id, user, data)


@router.get("/chats/{chat_id}", response_model=ChatOut)
def get_chat(chat_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return chat_service.get_chat(db, chat_id, user)


@router.patch("/chats/{chat_id}", response_model=ChatOut)
def rename_chat(
    chat_id: int,
    data: ChatUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return chat_service.rename_chat(db, chat_id, user, data)


@router.delete("/chats/{chat_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_chat(
    chat_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    chat_service.archive_chat(db, chat_id, user)


@router.get("/chats/{chat_id}/messages", response_model=list[MessageOut])
def list_messages(
    chat_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    chat = chat_service.get_chat(db, chat_id, user)
    return chat.messages


@router.post("/chats/{chat_id}/messages")
def ask(
    chat_id: int,
    data: AskRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    analytics_db: Session = Depends(get_analytics_db),
):
    from app.models import ProjectRole

    chat = chat_service.get_chat(db, chat_id, user, ProjectRole.editor)
    filter_spec = chat.filter_spec or {}

    # Persist the user's message immediately.
    db.add(Message(chat_id=chat.id, role=MessageRole.user, content=data.question))
    db.commit()

    def event_stream():
        final_payload = None
        try:
            for event in chat_engine.answer_stream(analytics_db, filter_spec, data.question):
                if event.get("type") == "final":
                    final_payload = event
                yield f"data: {json.dumps(event, default=str)}\n\n"
        except Exception as e:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"
            final_payload = {"content": "", "error": str(e)}

        # Persist the assistant message after streaming completes.
        if final_payload is not None:
            msg = Message(
                chat_id=chat.id,
                role=MessageRole.assistant,
                content=final_payload.get("content", ""),
                generated_sql=final_payload.get("generated_sql"),
                result_snapshot=final_payload.get("result_snapshot"),
                chart_spec=final_payload.get("chart_spec"),
                model_used=final_payload.get("model_used"),
                token_usage=final_payload.get("token_usage"),
                latency_ms=final_payload.get("latency_ms"),
                error=final_payload.get("error"),
            )
            db.add(msg)
            db.commit()
            db.refresh(msg)
            yield f"data: {json.dumps({'type': 'saved', 'message_id': msg.id})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
