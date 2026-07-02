from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr

from app.models.project import ProjectRole


class ProjectCreate(BaseModel):
    name: str
    description: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    email: EmailStr
    name: str
    role: ProjectRole


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: str | None
    owner_id: int
    created_at: datetime
    updated_at: datetime
    role: ProjectRole | None = None
    chat_count: int | None = None


class MemberAdd(BaseModel):
    email: EmailStr
    role: ProjectRole = ProjectRole.viewer


class MemberRoleUpdate(BaseModel):
    role: ProjectRole
