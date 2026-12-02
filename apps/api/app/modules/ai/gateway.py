"""The single door to AI. Every feature calls `generate`; nothing talks to a provider directly.

It checks AI is set up, enforces the organisation's monthly budget, retries short outages,
and records every call in the usage ledger. Callers own the transaction and must commit
even when AIError is raised, so failed calls stay recorded.
"""

from __future__ import annotations

import logging
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.ai.models import AIUsageEvent
from app.modules.ai.providers import AIError, AIRequest, AIResult, GeminiProvider, Provider

log = logging.getLogger(__name__)

RETRY_DELAYS = (1.0, 3.0)
_override: Provider | None = None


@dataclass
class Caller:
    organization_id: uuid.UUID
    workspace_id: uuid.UUID | None
    user_id: uuid.UUID | None


def use_provider_for_tests(provider: Provider | None) -> None:
    global _override
    _override = provider


@lru_cache
def _configured() -> Provider | None:
    s = get_settings()
    if s.ai_provider == "gemini":
        return GeminiProvider(s.gemini_api_key, s.gemini_base_url, s.ai_timeout_seconds)
    return None


def get_provider() -> Provider:
    provider = _override or _configured()
    if provider is None:
        raise AIError(
            "AI is not set up yet. The account owner needs to add an AI key.", code="disabled"
        )
    return provider


def ai_status() -> dict:
    s = get_settings()
    return {
        "enabled": _override is not None or s.ai_provider != "none",
        "provider": "test" if _override else s.ai_provider,
        "models": {"fast": s.ai_model_fast, "quality": s.ai_model_quality},
        "monthly_token_limit": s.ai_monthly_token_limit,
    }


def _month_start() -> datetime:
    now = datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def tokens_used_this_month(db: Session, organization_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(
                func.coalesce(func.sum(AIUsageEvent.input_tokens + AIUsageEvent.output_tokens), 0)
            ).where(
                AIUsageEvent.organization_id == organization_id,
                AIUsageEvent.created_at >= _month_start(),
            )
        )
        or 0
    )


def generate(
    db: Session,
    caller: Caller,
    *,
    feature: str,
    system: str,
    prompt: str,
    tier: Literal["fast", "quality"] = "fast",
    max_output_tokens: int = 1024,
    temperature: float = 0.7,
    json_output: bool = False,
    sleep=time.sleep,
) -> AIResult:
    settings = get_settings()
    provider = get_provider()
    model = settings.ai_model_quality if tier == "quality" else settings.ai_model_fast

    used = tokens_used_this_month(db, caller.organization_id)
    if used >= settings.ai_monthly_token_limit:
        raise AIError("Your organisation has used this month's AI allowance.", code="budget")

    req = AIRequest(
        system=system,
        prompt=prompt,
        model=model,
        max_output_tokens=max_output_tokens,
        temperature=temperature,
        json_output=json_output,
    )
    attempts = 0
    while True:
        attempts += 1
        try:
            result = provider.generate(req)
        except AIError as exc:
            if exc.retryable and attempts <= len(RETRY_DELAYS):
                sleep(RETRY_DELAYS[attempts - 1])
                continue
            _record(
                db, caller, feature, provider.name, model, "error", attempts, error_code=exc.code
            )
            log.warning(
                "ai call failed: feature=%s code=%s attempts=%s", feature, exc.code, attempts
            )
            raise
        _record(
            db,
            caller,
            feature,
            provider.name,
            result.model,
            "ok",
            attempts,
            input_tokens=result.input_tokens,
            output_tokens=result.output_tokens,
            latency_ms=result.latency_ms,
        )
        return result


def _record(
    db,
    caller,
    feature,
    provider,
    model,
    status,
    attempts,
    *,
    error_code=None,
    input_tokens=0,
    output_tokens=0,
    latency_ms=0,
) -> None:
    db.add(
        AIUsageEvent(
            organization_id=caller.organization_id,
            workspace_id=caller.workspace_id,
            user_id=caller.user_id,
            feature=feature,
            provider=provider,
            model=model[:100],
            status=status,
            error_code=error_code,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
            attempts=attempts,
        )
    )
    db.flush()


def startup_check() -> str:
    """Confirm the key works and the configured models exist. Free: lists models only."""
    s = get_settings()
    provider = _configured()
    if provider is None:
        return "AI is off (no key set)"
    try:
        models = set(provider.list_models())
    except AIError as exc:
        return f"FAILED: {exc} ({exc.code})"
    missing = [m for m in (s.ai_model_fast, s.ai_model_quality) if m not in models]
    if missing:
        sample = ", ".join(sorted(m for m in models if "flash" in m)[:8])
        return f"FAILED: model(s) not available: {', '.join(missing)}. Flash models: {sample}"
    return f"ok ({provider.name}: {s.ai_model_fast}, {s.ai_model_quality})"
