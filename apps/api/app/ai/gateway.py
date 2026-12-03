"""The model gateway: the only way the app talks to AI.

Every call goes through `complete()`, which:
  1. picks the provider and model for the requested level ("fast" or "smart"),
  2. refuses the call if it could push the customer over their monthly AI budget,
  3. calls the provider, retrying only short-lived problems (rate limit, outage, timeout),
  4. records tokens and cost for every attempt that reached a decision (ok, error, blocked).

Usage records are written in their own transaction, so a cost is kept even when the
caller's work later fails and is rolled back.
"""

import logging
import time
import uuid
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import providers
from app.ai.models import AIUsageRecord, ModelPolicy, ModelProvider
from app.ai.providers import ChatRequest, ChatResult, ProviderError
from app.core.config import get_settings
from app.core.crypto import DecryptionError, decrypt
from app.core.tenancy import (
    ADMIN_KEY,
    ORG_KEY,
    USER_KEY,
    set_platform_admin_context,
    set_tenant_context,
)
from app.modules.organizations.models import Organization

log = logging.getLogger(__name__)

MTOK = Decimal(1_000_000)
MICRO = Decimal("0.000001")

# Tests point these at their own session / a no-op sleep.
USAGE_SESSION_OVERRIDE: Session | None = None
_sleep = time.sleep


class AIError(Exception):
    status_code = 502

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class AINotConfigured(AIError):
    status_code = 503


class AIBudgetExceeded(AIError):
    status_code = 402


class AIProviderFailed(AIError):
    status_code = 502


@dataclass(frozen=True)
class CallContext:
    """Who the call is for. `organization_id` is empty only for a platform admin's test."""

    purpose: str
    organization_id: uuid.UUID | None
    workspace_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    task_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Route:
    kind: str  # anthropic | openai | gemini | ollama | practice
    model: str
    input_price: Decimal
    output_price: Decimal
    max_output_tokens: int
    api_key: str | None = None
    base_url: str | None = None


def key_context(provider_id: uuid.UUID) -> str:
    """Binds an encrypted key to its provider row (a copied value will not decrypt)."""
    return f"model_provider:{provider_id}"


def resolve_route(db: Session, tier: str) -> Route:
    policy = db.get(ModelPolicy, tier)
    provider = db.get(ModelProvider, policy.provider_id) if policy else None
    if policy and provider and provider.enabled:
        api_key = None
        if provider.api_key_encrypted:
            try:
                api_key = decrypt(provider.api_key_encrypted, key_context(provider.id))
            except DecryptionError as exc:
                raise AINotConfigured("key_unreadable", "The AI key could not be read") from exc
        if provider.kind in ("anthropic", "openai", "gemini") and not api_key:
            raise AINotConfigured("key_missing", "The AI provider has no API key yet")
        return Route(
            kind=provider.kind,
            model=policy.model,
            input_price=policy.input_price_per_mtok_usd,
            output_price=policy.output_price_per_mtok_usd,
            max_output_tokens=policy.max_output_tokens,
            api_key=api_key,
            base_url=provider.base_url,
        )
    if get_settings().ai_practice_allowed:
        return Route("practice", providers.PRACTICE_MODEL, Decimal(0), Decimal(0), 4000)
    raise AINotConfigured("not_configured", "AI is not set up yet. Please try again later.")


def cost_of(route: Route, input_tokens: int, output_tokens: int) -> Decimal:
    cost = Decimal(input_tokens) * route.input_price + Decimal(output_tokens) * route.output_price
    return (cost / MTOK).quantize(MICRO, rounding=ROUND_HALF_UP)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def monthly_budget(db: Session, organization_id: uuid.UUID) -> Decimal:
    org = db.get(Organization, organization_id)
    if org is not None and org.ai_monthly_budget_usd is not None:
        return org.ai_monthly_budget_usd
    return get_settings().ai_default_monthly_budget_usd


def spent_this_month(db: Session, organization_id: uuid.UUID) -> Decimal:
    total = db.scalar(
        select(func.coalesce(func.sum(AIUsageRecord.cost_usd), 0)).where(
            AIUsageRecord.organization_id == organization_id,
            AIUsageRecord.created_at >= month_start(),
        )
    )
    return Decimal(total)


def _save_usage(db: Session, record: AIUsageRecord) -> None:
    if USAGE_SESSION_OVERRIDE is not None:
        USAGE_SESSION_OVERRIDE.add(record)
        USAGE_SESSION_OVERRIDE.flush()
        return
    from app.core.database import get_engine

    own = Session(get_engine(), expire_on_commit=False)
    try:
        if db.info.get(ADMIN_KEY):
            set_platform_admin_context(own, db.info.get(USER_KEY))
        else:
            set_tenant_context(own, db.info.get(ORG_KEY), db.info.get(USER_KEY))
        own.add(record)
        own.commit()
    except Exception:  # never hide the caller's real result because bookkeeping failed
        own.rollback()
        log.exception("Could not save an AI usage record (purpose=%s)", record.purpose)
    finally:
        own.close()


def _record(
    db: Session,
    ctx: CallContext,
    tier: str,
    route: Route,
    *,
    status: str,
    result: ChatResult | None = None,
    error_code: str | None = None,
    latency_ms: int = 0,
) -> AIUsageRecord:
    rec = AIUsageRecord(
        organization_id=ctx.organization_id,
        workspace_id=ctx.workspace_id,
        user_id=ctx.user_id,
        task_id=ctx.task_id,
        purpose=ctx.purpose[:80],
        tier=tier,
        provider_kind=route.kind,
        model=(result.model if result else route.model)[:120],
        input_tokens=result.input_tokens if result else 0,
        output_tokens=result.output_tokens if result else 0,
        cost_usd=cost_of(route, result.input_tokens, result.output_tokens) if result else 0,
        status=status,
        error_code=error_code,
        latency_ms=latency_ms,
    )
    _save_usage(db, rec)
    return rec


def _call(route: Route, req: ChatRequest, timeout: float) -> ChatResult:
    if route.kind == "practice":
        return providers.practice_complete(req)
    if route.kind == "anthropic":
        return providers.anthropic_complete(
            req, model=route.model, api_key=route.api_key or "", timeout=timeout
        )
    if route.kind == "openai":
        return providers.openai_complete(
            req, model=route.model, api_key=route.api_key or "", timeout=timeout
        )
    if route.kind == "gemini":
        return providers.gemini_complete(
            req, model=route.model, api_key=route.api_key or "", timeout=timeout
        )
    if route.kind == "ollama":
        if not route.base_url:
            raise ProviderError("no_base_url", "Ollama has no server address", retryable=False)
        return providers.ollama_complete(
            req, model=route.model, base_url=route.base_url, api_key=route.api_key, timeout=timeout
        )
    raise ProviderError("unknown_provider", "Unknown AI provider", retryable=False)


def complete(
    db: Session,
    ctx: CallContext,
    req: ChatRequest,
    *,
    tier: str = "fast",
    budget_headroom_usd: Decimal | None = None,
) -> ChatResult:
    """Run one AI call for `ctx`. Raises an AIError subclass when the call cannot be made.

    `budget_headroom_usd` lets the task engine (Stage 2) pass a task's own remaining budget;
    the call is refused if its worst-case cost would exceed it.
    """
    if tier not in ("fast", "smart"):
        raise ValueError(f"Unknown AI level: {tier}")
    settings = get_settings()
    route = resolve_route(db, tier)
    req = replace(
        req, max_output_tokens=max(16, min(req.max_output_tokens, route.max_output_tokens))
    )

    # Worst case: everything we send, plus the longest answer we allow.
    prompt_text = req.system + "".join(m.content for m in req.messages)
    worst = cost_of(route, providers.estimate_tokens(prompt_text), req.max_output_tokens)
    if budget_headroom_usd is not None and worst > budget_headroom_usd:
        _record(db, ctx, tier, route, status="blocked", error_code="task_budget")
        raise AIBudgetExceeded("task_budget", "This task has reached its AI budget")
    if ctx.organization_id is not None:
        budget = monthly_budget(db, ctx.organization_id)
        if spent_this_month(db, ctx.organization_id) + worst > budget:
            _record(db, ctx, tier, route, status="blocked", error_code="monthly_budget")
            raise AIBudgetExceeded(
                "monthly_budget", "Your AI budget for this month has been reached"
            )

    attempts = settings.ai_max_retries + 1
    for attempt in range(1, attempts + 1):
        started = time.monotonic()
        try:
            result = _call(route, req, float(settings.ai_request_timeout_seconds))
        except ProviderError as exc:
            latency = int((time.monotonic() - started) * 1000)
            if exc.retryable and attempt < attempts:
                log.warning("AI call retry %s/%s (%s)", attempt, attempts - 1, exc.code)
                _sleep(min(8.0, 1.5 * 2 ** (attempt - 1)))
                continue
            _record(
                db, ctx, tier, route, status="error", error_code=exc.code[:60], latency_ms=latency
            )
            raise AIProviderFailed(exc.code, str(exc)) from exc
        latency = int((time.monotonic() - started) * 1000)
        _record(db, ctx, tier, route, status="ok", result=result, latency_ms=latency)
        return result
    raise AssertionError("unreachable")  # pragma: no cover
