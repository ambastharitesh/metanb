from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Chat, ProjectRole, User
from app.schemas.chat import ChatCreate, ChatUpdate
from app.services.project_service import require_role


def create_chat(db: Session, project_id: int, user: User, data: ChatCreate) -> Chat:
    require_role(db, project_id, user.id, ProjectRole.editor)
    chat = Chat(
        project_id=project_id,
        created_by=user.id,
        title=data.title or "New chat",
        filter_spec=data.filter_spec.model_dump(by_alias=True),
    )
    db.add(chat)
    db.commit()
    db.refresh(chat)
    return chat


def list_chats(db: Session, project_id: int, user: User) -> list[Chat]:
    require_role(db, project_id, user.id, ProjectRole.viewer)
    return list(
        db.scalars(
            select(Chat)
            .where(Chat.project_id == project_id, Chat.archived_at.is_(None))
            .order_by(Chat.updated_at.desc())
        )
    )


def get_chat(db: Session, chat_id: int, user: User, minimum: ProjectRole = ProjectRole.viewer) -> Chat:
    chat = db.get(Chat, chat_id)
    if not chat or chat.archived_at is not None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Chat not found.")
    require_role(db, chat.project_id, user.id, minimum)
    return chat


def rename_chat(db: Session, chat_id: int, user: User, data: ChatUpdate) -> Chat:
    chat = get_chat(db, chat_id, user, ProjectRole.editor)
    chat.title = data.title
    db.commit()
    db.refresh(chat)
    return chat


def archive_chat(db: Session, chat_id: int, user: User) -> None:
    chat = get_chat(db, chat_id, user, ProjectRole.editor)
    chat.archived_at = datetime.now(timezone.utc)
    db.commit()
