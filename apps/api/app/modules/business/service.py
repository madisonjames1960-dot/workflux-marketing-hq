"""Business and brand profile logic. Callers own the transaction."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import TenantContext
from app.modules.audit.service import record_event
from app.modules.business import catalog
from app.modules.business.models import BrandProfile, BusinessProfile
from app.modules.business.schemas import BrandProfileUpdate, BusinessProfileUpdate


class ProfileError(ValueError):
    status_code = 400


BUSINESS_FIELDS = [
    "business_name",
    "industry",
    "description",
    "website",
    "headquarters",
    "operating_markets",
    "products_services",
    "target_customers",
    "customer_demographics",
    "competitors",
    "marketing_objectives",
    "marketing_channels",
    "monthly_budget",
    "budget_currency",
    "onboarding_step",
]
BRAND_FIELDS = [
    "has_guidelines",
    "tagline",
    "mission",
    "positioning",
    "values",
    "tone_traits",
    "tone_do",
    "tone_dont",
    "words_to_avoid",
    "colours",
    "fonts",
    "logo_asset_id",
]


def _empty(model) -> dict[str, Any]:
    """Defaults for a profile that has not been saved yet (no write on read)."""
    out: dict[str, Any] = {}
    for col in model.__table__.columns:
        if col.name in (
            "id",
            "organization_id",
            "workspace_id",
            "created_at",
            "updated_at",
            "updated_by_user_id",
            "onboarding_completed_at",
            "logo_asset_id",
        ):
            continue
        default = col.default.arg if col.default is not None else None
        out[col.name] = default({}) if callable(default) else default
    return out


def _get(db: Session, model, tenant: TenantContext):
    return db.scalar(select(model).where(model.workspace_id == tenant.workspace.id))


def _get_or_create(db: Session, model, tenant: TenantContext):
    row = _get(db, model, tenant)
    if row is None:
        row = model(organization_id=tenant.organization.id, workspace_id=tenant.workspace.id)
        for k, v in _empty(model).items():
            setattr(row, k, v)
        db.add(row)
    return row


def _jsonable(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    if hasattr(value, "scheme") and hasattr(value, "host"):  # pydantic URL
        return str(value)
    return value


def _apply(db, row, update, fields, tenant, action):
    changed = []
    for name in update.model_fields_set:
        if name not in fields:
            continue
        value = _jsonable(getattr(update, name))
        if (
            name
            in (
                "operating_markets",
                "products_services",
                "competitors",
                "values",
                "tone_traits",
                "tone_do",
                "tone_dont",
                "words_to_avoid",
                "colours",
                "fonts",
                "marketing_objectives",
                "marketing_channels",
            )
            and value is None
        ):
            value = []
        if name == "customer_demographics" and value is None:
            value = {}
        if getattr(row, name) != value:
            setattr(row, name, value)
            changed.append(name)
    row.updated_by_user_id = tenant.user.id
    db.flush()
    if changed:
        record_event(
            db,
            action=action,
            organization_id=tenant.organization.id,
            actor_user_id=tenant.user.id,
            target_type="workspace",
            target_id=str(tenant.workspace.id),
            details={"fields": sorted(changed)},
        )
    return row


# --- Business profile ------------------------------------------------------------------


def business_view(db: Session, tenant: TenantContext) -> dict:
    row = _get(db, BusinessProfile, tenant)
    data = _empty(BusinessProfile) if row is None else {f: getattr(row, f) for f in BUSINESS_FIELDS}
    if data.get("monthly_budget") is not None:
        data["monthly_budget"] = str(data["monthly_budget"])
    data["onboarding_completed_at"] = row.onboarding_completed_at if row else None
    data["checklist"] = checklist(data)
    done = [c for c in data["checklist"] if c["done"]]
    data["progress_percent"] = round(100 * len(done) / len(data["checklist"]))
    data["ready_to_complete"] = all(c["done"] for c in data["checklist"] if c["required"])
    return data


def checklist(d: dict) -> list[dict]:
    return [
        {
            "key": "basics",
            "label": "Business name, industry and description",
            "required": True,
            "done": bool(d.get("business_name") and d.get("industry") and d.get("description")),
        },
        {
            "key": "location",
            "label": "Where you are and where you sell",
            "required": False,
            "done": bool(d.get("headquarters") or d.get("operating_markets")),
        },
        {
            "key": "offer",
            "label": "Products and services",
            "required": True,
            "done": bool(d.get("products_services")),
        },
        {
            "key": "customers",
            "label": "Who your customers are",
            "required": True,
            "done": bool(d.get("target_customers")),
        },
        {
            "key": "competitors",
            "label": "Competitors",
            "required": False,
            "done": bool(d.get("competitors")),
        },
        {
            "key": "goals",
            "label": "Marketing goals and channels",
            "required": True,
            "done": bool(d.get("marketing_objectives") and d.get("marketing_channels")),
        },
        {
            "key": "budget",
            "label": "Marketing budget",
            "required": False,
            "done": d.get("monthly_budget") is not None and bool(d.get("budget_currency")),
        },
    ]


def update_business(db: Session, tenant: TenantContext, update: BusinessProfileUpdate) -> dict:
    if update.monthly_budget is not None and update.budget_currency is None:
        existing = _get(db, BusinessProfile, tenant)
        if existing is None or not existing.budget_currency:
            raise ProfileError("Choose a currency for the budget")
    row = _get_or_create(db, BusinessProfile, tenant)
    _apply(db, row, update, BUSINESS_FIELDS, tenant, "business_profile.updated")
    return business_view(db, tenant)


def complete_onboarding(db: Session, tenant: TenantContext) -> dict:
    view = business_view(db, tenant)
    missing = [c["label"] for c in view["checklist"] if c["required"] and not c["done"]]
    if missing:
        raise ProfileError("Please finish: " + "; ".join(missing))
    row = _get(db, BusinessProfile, tenant)
    if row.onboarding_completed_at is None:
        row.onboarding_completed_at = datetime.now(UTC)
        record_event(
            db,
            action="onboarding.completed",
            organization_id=tenant.organization.id,
            actor_user_id=tenant.user.id,
            target_type="workspace",
            target_id=str(tenant.workspace.id),
        )
    db.flush()
    return business_view(db, tenant)


# --- Brand profile ---------------------------------------------------------------------


def brand_view(db: Session, tenant: TenantContext) -> dict:
    row = _get(db, BrandProfile, tenant)
    data = _empty(BrandProfile) if row is None else {f: getattr(row, f) for f in BRAND_FIELDS}
    data["logo_asset_id"] = row.logo_asset_id if row else None
    data["logo_url"] = (
        f"/api/brand-assets/{data['logo_asset_id']}/file" if data["logo_asset_id"] else None
    )
    return data


def update_brand(db: Session, tenant: TenantContext, update: BrandProfileUpdate) -> dict:
    if update.logo_asset_id is not None:
        from app.modules.library.models import BrandAsset

        asset = db.get(BrandAsset, update.logo_asset_id)
        if (
            asset is None
            or asset.workspace_id != tenant.workspace.id
            or not asset.content_type.startswith("image/")
        ):
            raise ProfileError("Choose an image uploaded to this workspace as the logo")
    row = _get_or_create(db, BrandProfile, tenant)
    _apply(db, row, update, BRAND_FIELDS, tenant, "brand_profile.updated")
    return brand_view(db, tenant)


# --- Brand builder (for businesses without guidelines) ---------------------------------

TRAIT_GUIDANCE = {
    "friendly": (
        ["Write like you talk to a neighbour", "Use first names and 'you'"],
        ["Sound stiff or corporate"],
    ),
    "professional": (
        ["Be clear and precise", "Back claims with facts"],
        ["Use slang or too many emojis"],
    ),
    "playful": (
        ["Use light humour and emojis where it fits", "Keep sentences short"],
        ["Joke about customers' problems"],
    ),
    "bold": (
        ["Make confident, direct statements", "Lead with the main benefit"],
        ["Hedge with 'maybe' or 'we think'"],
    ),
    "warm": (["Show you care about the customer", "Thank people often"], ["Sound cold or pushy"]),
    "expert": (
        ["Teach something useful in posts", "Explain the 'why'"],
        ["Use jargon without explaining it"],
    ),
    "calm": (["Use gentle, reassuring words"], ["Use pressure like 'last chance!!!'"]),
    "luxurious": (
        ["Use rich, precise descriptions", "Keep it understated"],
        ["Shout about discounts"],
    ),
    "simple": (["Use everyday words", "One idea per sentence"], ["Write long paragraphs"]),
    "inspiring": (
        ["Share customer success stories", "Paint the better future"],
        ["Make promises you cannot keep"],
    ),
    "witty": (["Use clever wordplay sparingly"], ["Let jokes hide the message"]),
    "caring": (
        ["Acknowledge customer feelings", "Offer help first"],
        ["Ignore complaints or questions"],
    ),
}

PALETTES = {
    "default": [
        ("Primary", "#4F46E5"),
        ("Accent", "#F59E0B"),
        ("Dark", "#111827"),
        ("Light", "#F9FAFB"),
    ],
    "food_restaurants": [
        ("Primary", "#C2410C"),
        ("Accent", "#FACC15"),
        ("Dark", "#1C1917"),
        ("Light", "#FFF7ED"),
    ],
    "fashion_beauty": [
        ("Primary", "#9D174D"),
        ("Accent", "#D4AF37"),
        ("Dark", "#18181B"),
        ("Light", "#FDF2F8"),
    ],
    "professional_services": [
        ("Primary", "#1E3A8A"),
        ("Accent", "#0EA5E9"),
        ("Dark", "#0F172A"),
        ("Light", "#F8FAFC"),
    ],
    "health_wellness": [
        ("Primary", "#047857"),
        ("Accent", "#34D399"),
        ("Dark", "#064E3B"),
        ("Light", "#ECFDF5"),
    ],
    "technology_software": [
        ("Primary", "#4338CA"),
        ("Accent", "#06B6D4"),
        ("Dark", "#0F172A"),
        ("Light", "#EEF2FF"),
    ],
    "cleaning_home_services": [
        ("Primary", "#0369A1"),
        ("Accent", "#22C55E"),
        ("Dark", "#0C4A6E"),
        ("Light", "#F0F9FF"),
    ],
}


def brand_suggestions(db: Session, tenant: TenantContext) -> dict:
    """Starting points built from the business profile. Rules only, no AI: the Brand Manager
    AI employee (Phase 4) will refine these."""
    business = business_view(db, tenant)
    brand = brand_view(db, tenant)
    industry = business.get("industry") or "other"
    traits = brand.get("tone_traits") or ["friendly", "professional"]
    do, dont = [], []
    for t in traits:
        d, n = TRAIT_GUIDANCE.get(t, ([], []))
        do += d
        dont += n
    palette = PALETTES.get(industry, PALETTES["default"])
    name = business.get("business_name") or "Your business"
    return {
        "tone_traits": traits,
        "tone_do": list(dict.fromkeys(do))[:10],
        "tone_dont": list(dict.fromkeys(dont))[:10],
        "colours": [{"name": n, "hex": h, "usage": ""} for n, h in palette],
        "fonts": [
            {"name": "Inter", "usage": "Headings and text"},
            {"name": "Georgia", "usage": "Quotes and special text"},
        ],
        "values": ["Quality", "Honesty", "Customer care"],
        "mission_starter": f"{name} helps {business.get('target_customers') or 'our customers'} "
        "by ...",
        "industry_label": catalog.INDUSTRIES.get(industry, {}).get("label"),
    }


def brand_guide(db: Session, tenant: TenantContext) -> dict:
    """Everything the AI employees and the team need to stay on-brand, in one place."""
    business = business_view(db, tenant)
    brand = brand_view(db, tenant)
    missing = [c["label"] for c in business["checklist"] if c["required"] and not c["done"]]
    for key, label in [
        ("tagline", "Tagline"),
        ("tone_traits", "Tone of voice"),
        ("colours", "Brand colours"),
    ]:
        if not brand.get(key):
            missing.append(label)
    return {
        "workspace": {"id": tenant.workspace.id, "name": tenant.workspace.name},
        "business": {k: business[k] for k in BUSINESS_FIELDS if k != "onboarding_step"},
        "brand": brand,
        "industry_label": catalog.INDUSTRIES.get(business.get("industry") or "", {}).get("label"),
        "objective_labels": [catalog.OBJECTIVES[o] for o in business["marketing_objectives"]],
        "channel_labels": [catalog.CHANNELS[c] for c in business["marketing_channels"]],
        "missing": missing,
    }
