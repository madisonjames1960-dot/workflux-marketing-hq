"""Social accounts added by username (no login needed).

A username lets the app show and link the account, tell the AI team the handles, and offer
one-tap posting (the platform opens with the post typed; the owner taps "Post"). Posting
automatically still needs the platform's own login approval (see Integrations).
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base, get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.core.models import UUIDPrimaryKey
from app.modules.audit.service import record_event

# platform -> (label, username rule, profile address, how to describe the rule)
PLATFORMS: dict[str, tuple[str, str, str, str]] = {
    "instagram": (
        "Instagram",
        r"[a-z0-9._]{1,30}",
        "https://www.instagram.com/{u}",
        "letters, numbers, . and _ (max 30)",
    ),
    "tiktok": (
        "TikTok",
        r"[a-z0-9._]{2,24}",
        "https://www.tiktok.com/@{u}",
        "letters, numbers, . and _ (2-24)",
    ),
    "x": (
        "X (Twitter)",
        r"[a-z0-9_]{1,15}",
        "https://x.com/{u}",
        "letters, numbers and _ (max 15)",
    ),
    "facebook": (
        "Facebook",
        r"[a-z0-9.]{5,50}",
        "https://www.facebook.com/{u}",
        "letters, numbers and . (5-50)",
    ),
    "linkedin": (
        "LinkedIn",
        r"(company|in)/[a-z0-9-]{2,100}",
        "https://www.linkedin.com/{u}",
        "a company or profile name, e.g. company/mamaput",
    ),
    "youtube": (
        "YouTube",
        r"[a-z0-9._-]{3,30}",
        "https://www.youtube.com/@{u}",
        "letters, numbers, ., _ and - (3-30)",
    ),
    "threads": (
        "Threads",
        r"[a-z0-9._]{1,30}",
        "https://www.threads.net/@{u}",
        "letters, numbers, . and _ (max 30)",
    ),
    "whatsapp": (
        "WhatsApp",
        r"[0-9]{8,15}",
        "https://wa.me/{u}",
        "your number with country code, e.g. 2348012345678",
    ),
}

_URL_PREFIX = re.compile(
    r"^(https?://)?(www\.|m\.)?(instagram\.com|tiktok\.com|x\.com|twitter\.com|facebook\.com|"
    r"fb\.com|linkedin\.com|youtube\.com|threads\.net|wa\.me)/",
    re.IGNORECASE,
)


def normalise(platform: str, raw: str) -> str:
    """Turn what the owner typed (name, @name or a profile link) into the plain username.
    Raises ValueError with a plain message when it does not fit the platform's rules."""
    if platform not in PLATFORMS:
        raise ValueError("Choose a supported platform")
    label, rule, _, hint = PLATFORMS[platform]
    v = (raw or "").strip()
    v = _URL_PREFIX.sub("", v)
    v = v.split("?")[0].split("#")[0].strip("/").strip()
    if platform == "whatsapp":
        v = re.sub(r"[\s()+-]", "", v)
        if v.startswith("0") and len(v) == 11:  # Nigerian local number -> +234
            v = "234" + v[1:]
    elif platform == "linkedin":
        v = v.lower()
        if not v.startswith(("company/", "in/")):
            v = "company/" + v.lstrip("@")
    else:
        v = v.lstrip("@").lower()
    if not re.fullmatch(rule, v):
        raise ValueError(f"That doesn't look like a {label} username: use {hint}")
    return v


def profile_url(platform: str, username: str) -> str:
    return PLATFORMS[platform][2].format(u=username)


class SocialProfile(UUIDPrimaryKey, Base):
    __tablename__ = "social_profiles"
    __table_args__ = (
        UniqueConstraint("workspace_id", "platform", "username", name="uq_social_profile"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    platform: Mapped[str] = mapped_column(String(20), nullable=False)
    username: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


def profiles_for(db: Session, workspace_id) -> list[SocialProfile]:
    return list(
        db.scalars(
            select(SocialProfile)
            .where(SocialProfile.workspace_id == workspace_id)
            .order_by(SocialProfile.platform, SocialProfile.username)
        )
    )


def handles_line(db: Session, workspace_id) -> str:
    """For the AI team: '- Social accounts: Instagram @x, TikTok @y'."""
    rows = profiles_for(db, workspace_id)
    if not rows:
        return ""
    parts = []
    for p in rows:
        label = PLATFORMS[p.platform][0]
        shown = (
            f"+{p.username}"
            if p.platform == "whatsapp"
            else (p.username if p.platform == "linkedin" else f"@{p.username}")
        )
        parts.append(f"{label} {shown}")
    return "- Social accounts: " + ", ".join(parts)


# --- API ---------------------------------------------------------------------------------

router = APIRouter(prefix="/api/integrations/profiles", tags=["integrations"])

MAX_PROFILES = 30


class ProfileIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    platform: str = Field(max_length=20)
    username: str = Field(min_length=1, max_length=300)


class ProfileOut(BaseModel):
    id: uuid.UUID
    platform: str
    platform_label: str
    username: str
    url: str
    created_at: datetime


def _out(p: SocialProfile) -> ProfileOut:
    return ProfileOut(
        id=p.id,
        platform=p.platform,
        platform_label=PLATFORMS[p.platform][0],
        username=p.username,
        url=profile_url(p.platform, p.username),
        created_at=p.created_at,
    )


@router.get("")
def list_profiles(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    return {
        "profiles": [_out(p) for p in profiles_for(db, tenant.workspace.id)],
        "platforms": [{"code": k, "label": v[0], "hint": v[3]} for k, v in PLATFORMS.items()],
    }


@router.post("", response_model=ProfileOut, status_code=201)
def add_profile(
    body: ProfileIn,
    tenant: TenantContext = Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    try:
        username = normalise(body.platform, body.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    existing = profiles_for(db, tenant.workspace.id)
    if any(p.platform == body.platform and p.username == username for p in existing):
        raise HTTPException(409, "This account is already added")
    if len(existing) >= MAX_PROFILES:
        raise HTTPException(409, "You have added the most accounts allowed")
    p = SocialProfile(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        platform=body.platform,
        username=username,
        created_by_user_id=tenant.user.id,
    )
    db.add(p)
    db.flush()
    record_event(
        db,
        action="social_profile.added",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="social_profile",
        target_id=str(p.id),
        details={"platform": p.platform, "username": username},
    )
    out = _out(p)
    db.commit()
    return out


@router.delete("/{profile_id}", status_code=204)
def remove_profile(
    profile_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    p = db.get(SocialProfile, profile_id)
    if p is None or p.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Account not found")
    record_event(
        db,
        action="social_profile.removed",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="social_profile",
        target_id=str(p.id),
        details={"platform": p.platform, "username": p.username},
    )
    db.delete(p)
    db.commit()
