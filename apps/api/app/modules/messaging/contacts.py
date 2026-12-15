"""Who may receive an email or SMS: audience filters, consent and the do-not-contact list.

Every campaign (later stages) gets its recipients from `recipients()`, so these rules live
in one place:
  * the lead matches the audience filters,
  * the lead agreed to marketing messages (leads found by AI start without consent),
  * the lead has an address for that channel,
  * the address is not on the do-not-contact list.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.orm import Session

from app.modules.crm.models import Lead
from app.modules.messaging.models import Suppression

DEFAULT_COUNTRY_CODE = "234"  # Nigeria; numbers written as 0803... are read as +234803...


def normalize_email(raw: str | None) -> str | None:
    if not raw:
        return None
    v = raw.strip().lower()
    return v if "@" in v and len(v) <= 320 else None


def normalize_phone(raw: str | None, country_code: str = DEFAULT_COUNTRY_CODE) -> str | None:
    """Return the number as +<country code><number>, or None if it cannot be a phone number."""
    if not raw:
        return None
    s = raw.strip()
    digits = re.sub(r"\D", "", s)
    if not digits:
        return None
    if s.startswith("+"):
        n = digits
    elif digits.startswith("00"):
        n = digits[2:]
    elif digits.startswith("0"):
        n = country_code + digits[1:]
    elif digits.startswith(country_code) and len(digits) > 10:
        n = digits
    elif len(digits) <= 10:
        n = country_code + digits
    else:
        n = digits
    return "+" + n if 8 <= len(n) <= 15 else None


def normalize(channel: str, raw: str | None) -> str | None:
    return normalize_email(raw) if channel == "email" else normalize_phone(raw)


@dataclass
class Filters:
    stages: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict | None) -> Filters:
        d = d or {}
        return cls(
            stages=list(d.get("stages") or []),
            tags=list(d.get("tags") or []),
            sources=list(d.get("sources") or []),
        )

    def as_dict(self) -> dict:
        return {"stages": self.stages, "tags": self.tags, "sources": self.sources}


@dataclass
class Recipient:
    lead_id: uuid.UUID
    name: str
    address: str  # normalised email or phone


@dataclass
class Count:
    matched: int = 0
    eligible: int = 0
    no_consent: int = 0
    no_address: int = 0
    do_not_contact: int = 0
    duplicates: int = 0


def matching_leads(db: Session, workspace_id: uuid.UUID, f: Filters) -> list[Lead]:
    stmt = select(Lead).where(Lead.workspace_id == workspace_id)
    if f.stages:
        stmt = stmt.where(Lead.stage.in_(f.stages))
    if f.sources:
        stmt = stmt.where(Lead.source.in_(f.sources))
    if f.tags:
        # JSONB "has any of these tags"
        stmt = stmt.where(Lead.tags.has_any(array(f.tags)))
    return list(db.scalars(stmt.order_by(Lead.created_at, Lead.id)))


def suppressed(db: Session, workspace_id: uuid.UUID, channel: str) -> set[str]:
    return set(
        db.scalars(
            select(Suppression.value).where(
                Suppression.workspace_id == workspace_id, Suppression.channel == channel
            )
        )
    )


def recipients(
    db: Session, workspace_id: uuid.UUID, f: Filters, channel: str
) -> tuple[list[Recipient], Count]:
    leads = matching_leads(db, workspace_id, f)
    blocked = suppressed(db, workspace_id, channel)
    count = Count(matched=len(leads))
    out: list[Recipient] = []
    seen: set[str] = set()
    for lead in leads:
        if not lead.marketing_consent:
            count.no_consent += 1
            continue
        addr = normalize(channel, lead.email if channel == "email" else lead.phone)
        if not addr:
            count.no_address += 1
            continue
        if addr in blocked:
            count.do_not_contact += 1
            continue
        if addr in seen:  # two leads with one address get one message
            count.duplicates += 1
            continue
        seen.add(addr)
        out.append(Recipient(lead_id=lead.id, name=lead.name, address=addr))
    count.eligible = len(out)
    return out, count
