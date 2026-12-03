"""Platform admin: AI providers, model levels, provider test, customer budgets, spend overview.

Reading needs any platform admin; changing needs a superadmin. API keys are write-only.
"""

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import gateway
from app.ai.models import AIUsageRecord, ModelPolicy, ModelProvider
from app.ai.providers import Message
from app.core.crypto import encrypt
from app.core.database import get_db
from app.core.deps import AdminContext, get_platform_admin, require_superadmin
from app.modules.audit.service import record_event
from app.modules.organizations.models import Organization

router = APIRouter(prefix="/api/admin/ai", tags=["platform admin: AI"])
budget_router = APIRouter(prefix="/api/admin/organizations", tags=["platform admin: AI"])


# --- Schemas -----------------------------------------------------------------------------


def _check_base_url(v: str | None) -> str | None:
    if v is None or v == "":
        return None
    parsed = urlparse(v)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("Use a full address starting with http:// or https://")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("The address cannot contain a login, '?' or '#'")
    return v.rstrip("/")


class ProviderCreate(BaseModel):
    kind: Literal["anthropic", "openai", "gemini", "ollama"]
    name: str = Field(min_length=1, max_length=100)
    base_url: str | None = Field(None, max_length=300)
    api_key: str | None = Field(None, min_length=8, max_length=500)

    @field_validator("base_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_base_url(v)


class ProviderUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    base_url: str | None = Field(None, max_length=300)
    api_key: str | None = Field(None, min_length=8, max_length=500)
    enabled: bool | None = None

    @field_validator("base_url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        return _check_base_url(v)


class ProviderOut(BaseModel):
    id: uuid.UUID
    kind: str
    name: str
    base_url: str | None
    enabled: bool
    key_set: bool
    key_last4: str | None


class PolicySet(BaseModel):
    provider_id: uuid.UUID
    model: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9._:/\-]+$")
    input_price_per_mtok_usd: Decimal = Field(ge=0, le=1000, decimal_places=4)
    output_price_per_mtok_usd: Decimal = Field(ge=0, le=1000, decimal_places=4)
    max_output_tokens: int = Field(2000, ge=16, le=64000)


class PolicyOut(PolicySet):
    tier: str
    provider_kind: str


class RouteOut(BaseModel):
    tier: str
    provider_kind: str
    model: str
    practice: bool


class TestCall(BaseModel):
    tier: Literal["fast", "smart"] = "fast"


class TestResult(BaseModel):
    ok: bool
    provider_kind: str
    model: str
    reply_preview: str
    input_tokens: int
    output_tokens: int


class BudgetSet(BaseModel):
    monthly_budget_usd: Decimal | None = Field(None, ge=0, le=100000, decimal_places=2)


class BudgetOut(BaseModel):
    organization_id: uuid.UUID
    monthly_budget_usd: Decimal
    uses_platform_default: bool


class SpendRow(BaseModel):
    organization_id: uuid.UUID | None
    organization_name: str | None
    calls: int
    blocked: int
    errors: int
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal


# --- Helpers -----------------------------------------------------------------------------


def _out(p: ModelProvider) -> ProviderOut:
    return ProviderOut(
        id=p.id,
        kind=p.kind,
        name=p.name,
        base_url=p.base_url,
        enabled=p.enabled,
        key_set=bool(p.api_key_encrypted),
        key_last4=p.api_key_last4,
    )


def _set_key(p: ModelProvider, key: str) -> None:
    p.api_key_encrypted = encrypt(key, gateway.key_context(p.id))
    p.api_key_last4 = key[-4:]


def _audit(db: Session, admin: AdminContext, action: str, target_id: str, details: dict) -> None:
    record_event(
        db,
        action=action,
        organization_id=None,
        actor_user_id=admin.user.id,
        target_type="ai",
        target_id=target_id,
        details=details,
    )


def _provider_or_404(db: Session, provider_id: uuid.UUID) -> ModelProvider:
    p = db.get(ModelProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Provider not found")
    return p


# --- Providers ---------------------------------------------------------------------------


@router.get("/providers", response_model=list[ProviderOut])
def list_providers(
    admin: AdminContext = Depends(get_platform_admin), db: Session = Depends(get_db)
) -> list[ProviderOut]:
    rows = db.scalars(select(ModelProvider).order_by(ModelProvider.created_at)).all()
    return [_out(p) for p in rows]


@router.post("/providers", response_model=ProviderOut, status_code=201)
def create_provider(
    body: ProviderCreate,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> ProviderOut:
    if body.kind == "ollama" and not body.base_url:
        raise HTTPException(422, "Ollama needs the server address")
    if body.kind != "ollama" and body.base_url:
        raise HTTPException(422, "Anthropic, OpenAI and Gemini always use their official address")
    if body.kind != "ollama" and not body.api_key:
        raise HTTPException(422, "Add the API key")
    p = ModelProvider(id=uuid.uuid4(), kind=body.kind, name=body.name, base_url=body.base_url)
    if body.api_key:
        _set_key(p, body.api_key)
    db.add(p)
    db.flush()
    _audit(db, admin, "ai.provider.created", str(p.id), {"kind": p.kind, "name": p.name})
    out = _out(p)
    db.commit()
    return out


@router.patch("/providers/{provider_id}", response_model=ProviderOut)
def update_provider(
    provider_id: uuid.UUID,
    body: ProviderUpdate,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> ProviderOut:
    p = _provider_or_404(db, provider_id)
    changed = []
    if body.name is not None:
        p.name = body.name
        changed.append("name")
    if "base_url" in body.model_fields_set:
        if p.kind != "ollama" and body.base_url:
            raise HTTPException(
                422, "Anthropic, OpenAI and Gemini always use their official address"
            )
        if p.kind == "ollama" and not body.base_url:
            raise HTTPException(422, "Ollama needs the server address")
        p.base_url = body.base_url
        changed.append("base_url")
    if body.api_key:
        _set_key(p, body.api_key)
        changed.append("api_key")
    if body.enabled is not None:
        p.enabled = body.enabled
        changed.append("enabled")
    db.flush()
    _audit(db, admin, "ai.provider.updated", str(p.id), {"changed": changed})
    out = _out(p)
    db.commit()
    return out


# --- Model levels ------------------------------------------------------------------------


def _policy_out(db: Session, pol: ModelPolicy) -> PolicyOut:
    provider = db.get(ModelProvider, pol.provider_id)
    return PolicyOut(
        tier=pol.tier,
        provider_id=pol.provider_id,
        provider_kind=provider.kind if provider else "",
        model=pol.model,
        input_price_per_mtok_usd=pol.input_price_per_mtok_usd,
        output_price_per_mtok_usd=pol.output_price_per_mtok_usd,
        max_output_tokens=pol.max_output_tokens,
    )


@router.get("/policies", response_model=list[PolicyOut])
def list_policies(
    admin: AdminContext = Depends(get_platform_admin), db: Session = Depends(get_db)
) -> list[PolicyOut]:
    return [_policy_out(db, p) for p in db.scalars(select(ModelPolicy).order_by(ModelPolicy.tier))]


@router.put("/policies/{tier}", response_model=PolicyOut)
def set_policy(
    tier: Literal["fast", "smart"],
    body: PolicySet,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> PolicyOut:
    _provider_or_404(db, body.provider_id)
    pol = db.get(ModelPolicy, tier) or ModelPolicy(tier=tier)
    pol.provider_id = body.provider_id
    pol.model = body.model
    pol.input_price_per_mtok_usd = body.input_price_per_mtok_usd
    pol.output_price_per_mtok_usd = body.output_price_per_mtok_usd
    pol.max_output_tokens = body.max_output_tokens
    db.add(pol)
    db.flush()
    _audit(
        db,
        admin,
        "ai.policy.set",
        tier,
        {"model": body.model, "provider_id": str(body.provider_id)},
    )
    out = _policy_out(db, pol)
    db.commit()
    return out


@router.get("/route", response_model=list[RouteOut])
def current_routes(
    admin: AdminContext = Depends(get_platform_admin), db: Session = Depends(get_db)
) -> list[RouteOut]:
    """What each level would use right now (shows when the practice provider is in use)."""
    out = []
    for tier in ("fast", "smart"):
        try:
            r = gateway.resolve_route(db, tier)
            out.append(
                RouteOut(
                    tier=tier, provider_kind=r.kind, model=r.model, practice=r.kind == "practice"
                )
            )
        except gateway.AIError:
            out.append(RouteOut(tier=tier, provider_kind="", model="", practice=False))
    return out


@router.post("/test", response_model=TestResult)
def test_provider(
    body: TestCall,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> TestResult:
    ctx = gateway.CallContext(
        purpose="admin.provider_test", organization_id=None, user_id=admin.user.id
    )
    req = gateway.ChatRequest(
        messages=[Message("user", "Reply with the single word: OK")], max_output_tokens=20
    )
    try:
        res = gateway.complete(db, ctx, req, tier=body.tier)
    except gateway.AIError as exc:
        raise HTTPException(exc.status_code, f"{exc} ({exc.code})") from exc
    route = gateway.resolve_route(db, body.tier)
    return TestResult(
        ok=True,
        provider_kind=route.kind,
        model=res.model,
        reply_preview=res.text[:200],
        input_tokens=res.input_tokens,
        output_tokens=res.output_tokens,
    )


@router.get("/spend", response_model=list[SpendRow])
def spend_overview(
    days: int = Query(30, ge=1, le=366),
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> list[SpendRow]:
    """AI calls and cost per customer. Shows numbers only, never prompts or answers."""
    since = datetime.now(UTC) - timedelta(days=days)
    u = AIUsageRecord
    rows = db.execute(
        select(
            u.organization_id,
            Organization.name,
            func.count(),
            func.count().filter(u.status == "blocked"),
            func.count().filter(u.status == "error"),
            func.coalesce(func.sum(u.input_tokens), 0),
            func.coalesce(func.sum(u.output_tokens), 0),
            func.coalesce(func.sum(u.cost_usd), 0),
        )
        .outerjoin(Organization, Organization.id == u.organization_id)
        .where(u.created_at >= since)
        .group_by(u.organization_id, Organization.name)
        .order_by(func.sum(u.cost_usd).desc())
    ).all()
    return [
        SpendRow(
            organization_id=r[0],
            organization_name=r[1],
            calls=r[2],
            blocked=r[3],
            errors=r[4],
            input_tokens=r[5],
            output_tokens=r[6],
            cost_usd=r[7],
        )
        for r in rows
    ]


# --- Customer budgets --------------------------------------------------------------------


@budget_router.put("/{org_id}/ai-budget", response_model=BudgetOut)
def set_org_budget(
    org_id: uuid.UUID,
    body: BudgetSet,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> BudgetOut:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    org.ai_monthly_budget_usd = body.monthly_budget_usd
    db.flush()
    _audit(
        db,
        admin,
        "ai.budget.set",
        str(org_id),
        {"monthly_budget_usd": str(body.monthly_budget_usd)},
    )
    out = BudgetOut(
        organization_id=org.id,
        monthly_budget_usd=gateway.monthly_budget(db, org.id),
        uses_platform_default=org.ai_monthly_budget_usd is None,
    )
    db.commit()
    return out
