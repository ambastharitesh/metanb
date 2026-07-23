from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Chat, Project, ProjectMember, ProjectRole, ProjectTag, User
from app.schemas.project import ProjectCreate, ProjectUpdate

# Role precedence for permission checks.
_RANK = {ProjectRole.viewer: 0, ProjectRole.editor: 1, ProjectRole.owner: 2}


def get_membership(db: Session, project_id: int, user_id: int) -> ProjectMember:
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == user_id,
        )
    )
    if not member:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    return member


def require_role(db: Session, project_id: int, user_id: int, minimum: ProjectRole) -> ProjectMember:
    member = get_membership(db, project_id, user_id)
    if _RANK[member.role] < _RANK[minimum]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions.")
    return member


def create_project(db: Session, owner: User, data: ProjectCreate) -> Project:
    project = Project(name=data.name, description=data.description, owner_id=owner.id)
    db.add(project)
    db.flush()
    db.add(ProjectMember(project_id=project.id, user_id=owner.id, role=ProjectRole.owner))
    db.commit()
    db.refresh(project)
    return project


def list_projects(db: Session, user: User, archived: bool = False) -> list[dict]:
    archived_cond = (
        Project.archived_at.isnot(None) if archived else Project.archived_at.is_(None)
    )
    rows = db.execute(
        select(Project, ProjectMember.role, func.count(Chat.id))
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .outerjoin(Chat, (Chat.project_id == Project.id) & (Chat.archived_at.is_(None)))
        .where(ProjectMember.user_id == user.id, archived_cond)
        .group_by(Project.id, ProjectMember.role)
        .order_by(Project.updated_at.desc())
    ).all()

    project_ids = [p.id for p, _, _ in rows]
    tags_by_project: dict[int, list[str]] = {}
    if project_ids:
        tag_rows = db.execute(
            select(ProjectTag.project_id, ProjectTag.label)
            .where(ProjectTag.project_id.in_(project_ids))
            .order_by(ProjectTag.label)
        ).all()
        for pid, label in tag_rows:
            tags_by_project.setdefault(pid, []).append(label)

    result = []
    for project, role, chat_count in rows:
        result.append(
            {
                "id": project.id,
                "name": project.name,
                "description": project.description,
                "owner_id": project.owner_id,
                "created_at": project.created_at,
                "updated_at": project.updated_at,
                "archived_at": project.archived_at,
                "role": role,
                "chat_count": chat_count,
                "tags": tags_by_project.get(project.id, []),
            }
        )
    return result


def update_project(db: Session, project_id: int, user: User, data: ProjectUpdate) -> Project:
    require_role(db, project_id, user.id, ProjectRole.editor)
    project = db.get(Project, project_id)
    if data.name is not None:
        project.name = data.name
    if data.description is not None:
        project.description = data.description
    db.commit()
    db.refresh(project)
    return project


def archive_project(db: Session, project_id: int, user: User) -> None:
    require_role(db, project_id, user.id, ProjectRole.owner)
    project = db.get(Project, project_id)
    from datetime import datetime, timezone

    project.archived_at = datetime.now(timezone.utc)
    db.commit()


def restore_project(db: Session, project_id: int, user: User) -> Project:
    require_role(db, project_id, user.id, ProjectRole.owner)
    project = db.get(Project, project_id)
    project.archived_at = None
    db.commit()
    db.refresh(project)
    return project


def add_tag(db: Session, project_id: int, user: User, label: str) -> list[str]:
    require_role(db, project_id, user.id, ProjectRole.editor)
    label = label.strip()[:64]
    if not label:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Tag label cannot be empty.")
    existing = db.scalar(
        select(ProjectTag).where(
            ProjectTag.project_id == project_id, ProjectTag.label == label
        )
    )
    if not existing:
        db.add(ProjectTag(project_id=project_id, label=label))
        db.commit()
    return _tags_for(db, project_id)


def remove_tag(db: Session, project_id: int, user: User, label: str) -> list[str]:
    require_role(db, project_id, user.id, ProjectRole.editor)
    tag = db.scalar(
        select(ProjectTag).where(
            ProjectTag.project_id == project_id, ProjectTag.label == label
        )
    )
    if tag:
        db.delete(tag)
        db.commit()
    return _tags_for(db, project_id)


def _tags_for(db: Session, project_id: int) -> list[str]:
    return list(
        db.scalars(
            select(ProjectTag.label)
            .where(ProjectTag.project_id == project_id)
            .order_by(ProjectTag.label)
        ).all()
    )


def list_members(db: Session, project_id: int, user: User) -> list[dict]:
    get_membership(db, project_id, user.id)
    rows = db.execute(
        select(ProjectMember, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
    ).all()
    return [
        {"user_id": u.id, "email": u.email, "name": u.name, "role": m.role}
        for m, u in rows
    ]


def add_member(db: Session, project_id: int, user: User, email: str, role: ProjectRole) -> dict:
    require_role(db, project_id, user.id, ProjectRole.owner)
    target = db.scalar(select(User).where(User.email == email))
    if not target:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No user with that email.")
    existing = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == target.id,
        )
    )
    if existing:
        existing.role = role
    else:
        db.add(ProjectMember(project_id=project_id, user_id=target.id, role=role))
    db.commit()
    return {"user_id": target.id, "email": target.email, "name": target.name, "role": role}


def remove_member(db: Session, project_id: int, user: User, target_user_id: int) -> None:
    require_role(db, project_id, user.id, ProjectRole.owner)
    project = db.get(Project, project_id)
    if project.owner_id == target_user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Cannot remove the project owner.")
    member = db.scalar(
        select(ProjectMember).where(
            ProjectMember.project_id == project_id,
            ProjectMember.user_id == target_user_id,
        )
    )
    if member:
        db.delete(member)
        db.commit()
