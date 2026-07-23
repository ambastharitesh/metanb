from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, get_db
from app.models import User
from app.schemas.project import (
    MemberAdd,
    MemberOut,
    MemberRoleUpdate,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    TagCreate,
)
from app.services import project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("", response_model=list[ProjectOut])
def list_projects(
    archived: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return project_service.list_projects(db, user, archived=archived)


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    data: ProjectCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return project_service.create_project(db, user, data)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int,
    data: ProjectUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return project_service.update_project(db, project_id, user, data)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_project(
    project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    project_service.archive_project(db, project_id, user)


@router.post("/{project_id}/restore", response_model=ProjectOut)
def restore_project(
    project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    project_service.restore_project(db, project_id, user)
    projects = project_service.list_projects(db, user)
    match = next((p for p in projects if p["id"] == project_id), None)
    if match is None:
        from fastapi import HTTPException

        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found.")
    return match


@router.post("/{project_id}/tags", response_model=list[str])
def add_tag(
    project_id: int,
    data: TagCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return project_service.add_tag(db, project_id, user, data.label)


@router.delete("/{project_id}/tags/{label}", response_model=list[str])
def remove_tag(
    project_id: int,
    label: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return project_service.remove_tag(db, project_id, user, label)


@router.get("/{project_id}/members", response_model=list[MemberOut])
def list_members(
    project_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return project_service.list_members(db, project_id, user)


@router.post("/{project_id}/members", response_model=MemberOut)
def add_member(
    project_id: int,
    data: MemberAdd,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return project_service.add_member(db, project_id, user, data.email, data.role)


@router.patch("/{project_id}/members/{target_user_id}", response_model=MemberOut)
def update_member_role(
    project_id: int,
    target_user_id: int,
    data: MemberRoleUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    members = {m["user_id"]: m for m in project_service.list_members(db, project_id, user)}
    target = members.get(target_user_id)
    email = target["email"] if target else None
    if not email:
        from fastapi import HTTPException

        raise HTTPException(status.HTTP_404_NOT_FOUND, "Member not found.")
    return project_service.add_member(db, project_id, user, email, data.role)


@router.delete(
    "/{project_id}/members/{target_user_id}", status_code=status.HTTP_204_NO_CONTENT
)
def remove_member(
    project_id: int,
    target_user_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    project_service.remove_member(db, project_id, user, target_user_id)
