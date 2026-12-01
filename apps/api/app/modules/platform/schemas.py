import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class AdminMe(BaseModel):
    user_id: uuid.UUID
    email: str
    role: str


class AdminOrgSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    kind: str
    status: str
    created_at: datetime
    member_count: int


class AdminOrgMember(BaseModel):
    full_name: str
    email: str
    role: str
    status: str


class AdminOrgDetail(AdminOrgSummary):
    members: list[AdminOrgMember]


class AdminOrgPage(BaseModel):
    items: list[AdminOrgSummary]
    total: int


class StatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    reason: str = Field(min_length=5, max_length=500)


class PlatformEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    action: str
    actor_user_id: uuid.UUID | None
    target_type: str | None
    target_id: str | None
    details: dict[str, Any]
    ip_address: Any | None
    created_at: datetime


class AdminCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    role: Literal["superadmin", "support"] = "support"


class AdminOut(BaseModel):
    user_id: uuid.UUID
    full_name: str
    email: str
    role: str
    created_at: datetime


class SupportRequestCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    organization_id: uuid.UUID
    reason: str = Field(min_length=10, max_length=1000)


class SupportGrantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    organization_id: uuid.UUID
    requested_by_user_id: uuid.UUID
    reason: str
    status: str
    decided_at: datetime | None
    expires_at: datetime | None
    created_at: datetime


class SupportDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hours: int | None = Field(default=None, ge=1, le=72)
