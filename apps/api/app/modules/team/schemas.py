import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

RoleKey = Literal["owner", "admin", "member", "viewer"]


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)
    role: RoleKey = "member"


class InvitationOut(BaseModel):
    id: uuid.UUID
    email: str
    role: str
    created_at: datetime
    expires_at: datetime
    expired: bool


class InvitationCreated(InvitationOut):
    # Shown once. Until email sending is built, the inviter shares this link themselves.
    invite_token: str


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=30, max_length=200)


class AcceptAsNewUser(TokenRequest):
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class InvitationPreview(BaseModel):
    organization_name: str
    organization_kind: str
    email: str
    role: str
    expires_at: datetime


class MemberOut(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    full_name: str
    email: str
    role: str
    status: str
    joined_at: datetime


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: RoleKey | None = None
    status: Literal["active", "disabled"] | None = None
