import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AccessOut(BaseModel):
    state: Literal["full", "read_only"]
    status: str
    plan: str | None
    plan_name: str
    max_users: int | None
    interval: str
    currency: str
    trial_ends_at: datetime | None
    current_period_end: datetime | None
    grace_ends_at: datetime | None
    days_left: int | None
    cancel_at_period_end: bool
    free_reason: str


class PlanOut(BaseModel):
    key: str
    name: str
    max_users: int | None
    prices: dict[str, dict[str, int]]


class OverviewOut(BaseModel):
    access: AccessOut
    active_members: int
    can_manage: bool
    payments_ready: bool
    currencies: list[str]
    plans: list[PlanOut]
    has_saved_card: bool
    # False while billing is switched off: no plans or Pay buttons.
    billing_enabled: bool = True


class CheckoutIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan: Literal["starter", "growth", "business"]
    interval: Literal["monthly", "yearly"] = "monthly"
    currency: Literal["NGN", "USD"] = "NGN"


class CheckoutOut(BaseModel):
    authorization_url: str
    reference: str


class ConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str = Field(pattern=r"^mhq-[0-9a-f]{20}$")


class ConfirmOut(BaseModel):
    status: str
    access: AccessOut


class CardLinkOut(BaseModel):
    link: str


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reference: str
    plan: str
    interval: str
    currency: str
    amount: int
    status: str
    paid_at: datetime | None
    created_at: datetime


# --- Platform admin ------------------------------------------------------------------------


class AdminBillingRow(AccessOut):
    organization_id: uuid.UUID
    name: str
    slug: str
    kind: str
    organization_status: str
    created_at: datetime
    owner_name: str | None
    owner_email: str | None
    active_members: int
    approval_status: str = "approved"
    approval_decided_at: datetime | None = None


class AdminBillingPage(BaseModel):
    items: list[AdminBillingRow]
    total: int
    # How many organisations are waiting for approval (whatever the filter).
    waiting: int = 0
    billing_enabled: bool = True
    approval_required: bool = True


class AdminApprovalAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["approve", "decline", "remove"]


class AdminBillingAction(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["extend_trial", "make_free", "end_free"]
    days: int | None = Field(None, ge=1, le=365)
    reason: str = Field("", max_length=300)

    @model_validator(mode="after")
    def _needs(self) -> "AdminBillingAction":
        if self.action == "extend_trial" and self.days is None:
            raise ValueError("Say how many days to add (1 to 365)")
        if self.action == "make_free" and len(self.reason) < 3:
            raise ValueError("Give a short reason for free access")
        return self
