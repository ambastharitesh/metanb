import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_analytics_db, get_current_user, get_db
from app.models import Message, MessageFeedback, MessageRole, ProjectRole, User
from app.schemas.chat import (
    AskRequest,
    ChallengeRequest,
    ChatCreate,
    ChatOut,
    ChatUpdate,
    FeedbackRequest,
    MessageOut,
)
from app.services import answer_cache, chat_engine, chat_service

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
    messages = chat.messages

    # Attach the latest verdict per message so the UI can render its approval state.
    rows = db.execute(
        select(MessageFeedback.message_id, MessageFeedback.verdict, MessageFeedback.id)
        .where(MessageFeedback.chat_id == chat.id)
        .order_by(MessageFeedback.id)
    ).all()
    latest: dict[int, str] = {mid: verdict for mid, verdict, _ in rows}
    for m in messages:
        m.feedback_verdict = latest.get(m.id)
    return messages


@router.post("/chats/{chat_id}/messages")
def ask(
    chat_id: int,
    data: AskRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    analytics_db: Session = Depends(get_analytics_db),
):
    chat = chat_service.get_chat(db, chat_id, user, ProjectRole.editor)
    filter_spec = chat.filter_spec or {}

    # Persist the user's message immediately.
    db.add(Message(chat_id=chat.id, role=MessageRole.user, content=data.question))
    db.commit()

    # Same question + same locked filters + same mode => replay the exact prior answer.
    cache_key = answer_cache.make_key(filter_spec, data.question, data.mode)
    cached = answer_cache.get(db, cache_key)

    def _sse(event: dict) -> str:
        return f"data: {json.dumps(event, default=str)}\n\n"

    def replay_cached(entry: dict):
        """Re-emit the stored answer's events so the UI renders it identically."""
        yield _sse({"type": "status", "text": "Returning the saved answer for this question..."})
        if entry.get("generated_sql"):
            yield _sse({"type": "sql", "sql": entry["generated_sql"]})
        if entry.get("content"):
            yield _sse({"type": "token", "text": entry["content"]})
        snap = entry.get("result_snapshot") or {}
        if snap.get("columns"):
            yield _sse({"type": "result", "columns": snap["columns"], "chart": entry.get("chart_spec")})
        if snap.get("sources"):
            yield _sse({"type": "sources", "sources": snap["sources"]})
        if snap.get("suggestions"):
            yield _sse({"type": "suggestions", "suggestions": snap["suggestions"]})
        yield _sse(
            {
                "type": "final",
                "content": entry.get("content", ""),
                "generated_sql": entry.get("generated_sql"),
                "result_snapshot": entry.get("result_snapshot"),
                "chart_spec": entry.get("chart_spec"),
                "model_used": entry.get("model_used"),
                "token_usage": None,
                "latency_ms": None,
                "error": None,
                "cached": True,
            }
        )

    def event_stream():
        final_payload: dict | None = None
        streamed_parts: list[str] = []  # partial answer text, salvaged on disconnect
        saved = {"done": False}

        def persist() -> int | None:
            """Persist the assistant message exactly once.

            Runs on the normal path AND in the finally below, so if the client
            disconnects mid-stream (GeneratorExit) we still save what we produced
            instead of losing the whole answer. First call wins.
            """
            if saved["done"]:
                return None
            payload = final_payload
            if payload is None:
                # Cut off before the terminal 'final' event — keep partial text.
                partial = "".join(streamed_parts).strip()
                if not partial:
                    return None
                payload = {"content": partial, "error": "interrupted"}
            saved["done"] = True
            try:
                msg = Message(
                    chat_id=chat.id,
                    role=MessageRole.assistant,
                    kind="answer",
                    cache_key=cache_key,
                    content=payload.get("content", "") or "",
                    generated_sql=payload.get("generated_sql"),
                    result_snapshot=payload.get("result_snapshot"),
                    chart_spec=payload.get("chart_spec"),
                    model_used=payload.get("model_used"),
                    token_usage=payload.get("token_usage"),
                    latency_ms=payload.get("latency_ms"),
                    error=payload.get("error"),
                )
                db.add(msg)
                db.commit()
                db.refresh(msg)
                return msg.id
            except Exception:  # noqa: BLE001 - never let persistence crash the stream
                db.rollback()
                return None

        try:
            if cached is not None:
                for chunk in replay_cached(cached):
                    yield chunk
                final_payload = {
                    "content": cached.get("content", ""),
                    "generated_sql": cached.get("generated_sql"),
                    "result_snapshot": cached.get("result_snapshot"),
                    "chart_spec": cached.get("chart_spec"),
                    "model_used": cached.get("model_used"),
                    "token_usage": None,
                    "latency_ms": None,
                    "error": None,
                }
            else:
                try:
                    for event in chat_engine.answer_stream(
                        analytics_db, filter_spec, data.question, data.mode
                    ):
                        etype = event.get("type")
                        if etype == "final":
                            final_payload = event
                        elif etype == "token":
                            streamed_parts.append(event.get("text") or "")
                        yield _sse(event)
                except Exception as e:  # noqa: BLE001
                    yield _sse({"type": "error", "error": str(e)})
                    final_payload = {
                        "content": "".join(streamed_parts),
                        "error": str(e),
                    }

                # Cache successful fresh answers so the next identical ask replays.
                if (
                    final_payload is not None
                    and final_payload.get("content")
                    and not final_payload.get("error")
                ):
                    try:
                        answer_cache.put(db, cache_key, data.question, filter_spec, final_payload)
                    except Exception:  # noqa: BLE001
                        db.rollback()  # caching is best-effort; never fail the answer

            message_id = persist()
            if message_id is not None:
                yield f"data: {json.dumps({'type': 'saved', 'message_id': message_id})}\n\n"
        finally:
            # If the client went away before we reached the 'saved' yield above,
            # this still commits the answer (no event can be sent on a dead stream).
            persist()

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
# Challenge & Defend
# ---------------------------------------------------------------------------

def _get_assistant_message(db: Session, chat, message_id: int) -> Message:
    msg = db.get(Message, message_id)
    if msg is None or msg.chat_id != chat.id or msg.role != MessageRole.assistant:
        raise HTTPException(status_code=404, detail="Assistant message not found in this chat")
    return msg


def _root_answer(db: Session, msg: Message) -> Message:
    """Resolve the original answer that a dispute turn hangs off of."""
    if msg.parent_id:
        parent = db.get(Message, msg.parent_id)
        if parent is not None:
            return parent
    return msg


def _question_for(db: Session, chat, answer: Message) -> str:
    """The user question that produced an answer (last user turn before it)."""
    row = db.execute(
        select(Message.content)
        .where(
            Message.chat_id == chat.id,
            Message.role == MessageRole.user,
            Message.id < answer.id,
        )
        .order_by(Message.id.desc())
        .limit(1)
    ).first()
    return row[0] if row else ""


def _record_feedback(db: Session, chat, message_id: int, verdict: str, reasons, note) -> None:
    prior = db.execute(
        select(MessageFeedback.id).where(MessageFeedback.message_id == message_id)
    ).all()
    db.add(
        MessageFeedback(
            message_id=message_id,
            chat_id=chat.id,
            verdict=verdict,
            reasons=reasons or [],
            note=(note or None),
            round=len(prior) + 1,
        )
    )
    db.commit()


@router.post("/chats/{chat_id}/messages/{message_id}/feedback")
def record_feedback(
    chat_id: int,
    message_id: int,
    data: FeedbackRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    chat = chat_service.get_chat(db, chat_id, user, ProjectRole.editor)
    msg = _get_assistant_message(db, chat, message_id)
    _record_feedback(db, chat, message_id, data.verdict, data.reasons, data.note)

    # A dispute retires the cached answer so it isn't replayed to anyone else.
    if data.verdict != "approved":
        answer_cache.delete(db, _root_answer(db, msg).cache_key)

    return {"ok": True, "verdict": data.verdict}


@router.post("/chats/{chat_id}/messages/{message_id}/challenge")
def challenge(
    chat_id: int,
    message_id: int,
    data: ChallengeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    analytics_db: Session = Depends(get_analytics_db),
):
    chat = chat_service.get_chat(db, chat_id, user, ProjectRole.editor)
    target = _get_assistant_message(db, chat, message_id)
    filter_spec = chat.filter_spec or {}

    root = _root_answer(db, target)
    question = _question_for(db, chat, root)
    evidence = {
        "content": root.content,
        "generated_sql": root.generated_sql,
        "result_snapshot": root.result_snapshot,
        "chart_spec": root.chart_spec,
    }
    objection = {"verdict": data.verdict, "reasons": data.reasons, "note": data.note}

    _record_feedback(db, chat, message_id, data.verdict, data.reasons, data.note)
    answer_cache.delete(db, root.cache_key)

    # Persist the user's objection as a critique turn so the debate reads naturally.
    critique_bits = []
    if data.reasons:
        critique_bits.append(", ".join(data.reasons))
    if data.note:
        critique_bits.append(data.note.strip())
    critique_text = " — ".join(critique_bits) or (
        "I have a reservation about this." if data.verdict == "reservation" else "I disagree with this."
    )
    db.add(
        Message(
            chat_id=chat.id,
            role=MessageRole.user,
            kind="critique",
            parent_id=root.id,
            content=critique_text,
        )
    )
    db.commit()

    def _sse(event: dict) -> str:
        return f"data: {json.dumps(event, default=str)}\n\n"

    def event_stream():
        final_payload: dict | None = None
        stance = "defend"
        streamed_parts: list[str] = []
        saved = {"done": False}

        def persist() -> int | None:
            if saved["done"]:
                return None
            payload = final_payload
            if payload is None:
                partial = "".join(streamed_parts).strip()
                if not partial:
                    return None
                payload = {"content": partial, "error": "interrupted"}
            saved["done"] = True
            kind = "correction" if stance == "concede" else "defense"
            try:
                msg = Message(
                    chat_id=chat.id,
                    role=MessageRole.assistant,
                    kind=kind,
                    parent_id=root.id,
                    content=payload.get("content", "") or "",
                    generated_sql=payload.get("generated_sql"),
                    result_snapshot=payload.get("result_snapshot"),
                    chart_spec=payload.get("chart_spec"),
                    model_used=payload.get("model_used"),
                    token_usage=payload.get("token_usage"),
                    latency_ms=payload.get("latency_ms"),
                    error=payload.get("error"),
                )
                db.add(msg)
                db.commit()
                db.refresh(msg)
                return msg.id
            except Exception:  # noqa: BLE001
                db.rollback()
                return None

        try:
            try:
                for event in chat_engine.challenge_stream(
                    analytics_db, filter_spec, question, evidence, objection, data.mode
                ):
                    etype = event.get("type")
                    if etype == "stance":
                        stance = event.get("stance", "defend")
                    elif etype == "final":
                        final_payload = event
                        stance = event.get("stance", stance)
                    elif etype == "token":
                        streamed_parts.append(event.get("text") or "")
                    yield _sse(event)
            except Exception as e:  # noqa: BLE001
                yield _sse({"type": "error", "error": str(e)})
                final_payload = {"content": "".join(streamed_parts), "error": str(e)}

            message_id_out = persist()
            if message_id_out is not None:
                yield _sse({"type": "saved", "message_id": message_id_out})
        finally:
            persist()

    return StreamingResponse(event_stream(), media_type="text/event-stream")
