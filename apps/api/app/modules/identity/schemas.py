import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=200)
    full_name: str = Field(min_length=2, max_length=200)
    organization_name: str = Field(min_length=2, max_length=200)
    organization_kind: Literal["business", "agency"] = "business"


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=200)


class SwitchOrganizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization_id: uuid.UUID


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    email_verified: bool = False


class OrganizationSummary(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    kind: str
    role: str
    # approved, or pending / declined / removed while the organisation may not be used.
    approval_status: str = "approved"


class ApprovalOut(BaseModel):
    """Set on the session while the current organisation is not approved."""

    status: str
    message: str
    organization_name: str


class SessionOut(BaseModel):
    user: UserOut
    organizations: list[OrganizationSummary]
    current_organization_id: uuid.UUID | None
    # Send this back in the X-CSRF-Token header on every POST/PUT/PATCH/DELETE.
    csrf_token: str
    mfa_enabled: bool = False
    # True right after the password step: send the code to /api/auth/mfa/verify next.
    mfa_required: bool = False
    # False while billing is switched off: no plans, trials or Pay buttons.
    billing_enabled: bool = True
    approval: ApprovalOut | None = None


class MfaCode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=6, max_length=20)


class MfaVerify(MfaCode):
    # "Remember this device": skip the code on this browser for 30 days.
    remember_device: bool = False


class MfaDisable(MfaCode):
    password: str = Field(min_length=1, max_length=200)


class MfaSendCode(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Literal["login", "setup", "disable"]


class MfaCodeSent(BaseModel):
    sent_to: str  # masked, e.g. il••••@gmail.com


class MfaStatus(BaseModel):
    enabled: bool
    method: str = "email"
    email: str  # masked
    remembered_devices: int = 0  # browsers that skip the code
    this_device_remembered: bool = False


class EmailTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=200)


class ForgotPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)


class ResetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=200)
    password: str = Field(min_length=1, max_length=200)
