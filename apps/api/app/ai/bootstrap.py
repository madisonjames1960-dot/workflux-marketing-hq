"""Startup helpers for AI: one-time Gemini setup from the hosting dashboard, and a health check."""

from __future__ import annotations

import logging
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import gateway, providers
from app.ai.models import ModelPolicy, ModelProvider
from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.tenancy import set_platform_admin_context

log = logging.getLogger("uvicorn.error")


def seed_gemini_from_env(db: Session) -> str:
    """Create the Gemini provider and both model levels, only if no provider exists yet.
    Never changes an existing setup (the platform admin owns it). The caller commits."""
    s = get_settings()
    if not s.gemini_api_key:
        return "skipped (no GEMINI_API_KEY)"
    set_platform_admin_context(db, None)
    if db.scalar(select(func.count()).select_from(ModelProvider)):
        return "skipped (AI provider already set up)"
    p = ModelProvider(id=uuid.uuid4(), kind="gemini", name="Google Gemini")
    p.api_key_encrypted = encrypt(s.gemini_api_key, gateway.key_context(p.id))
    p.api_key_last4 = s.gemini_api_key[-4:]
    db.add(p)
    db.flush()
    for tier, model in (("fast", s.gemini_fast_model), ("smart", s.gemini_smart_model)):
        db.add(
            ModelPolicy(
                tier=tier,
                provider_id=p.id,
                model=model,
                input_price_per_mtok_usd=s.gemini_input_price_per_mtok,
                output_price_per_mtok_usd=s.gemini_output_price_per_mtok,
                max_output_tokens=4000,
            )
        )
    db.flush()
    return f"created Gemini provider ({s.gemini_fast_model} / {s.gemini_smart_model})"


def health_check(db: Session) -> str:
    """Make one tiny real call per model level (a few tokens). Not charged to any customer."""
    results = []
    for tier in ("fast", "smart"):
        try:
            route = gateway.resolve_route(db, tier)
        except gateway.AINotConfigured as exc:
            return f"not set up ({exc})"
        if route.kind == "practice":
            return "practice mode only (no real AI provider yet)"
        req = providers.ChatRequest(
            messages=[providers.Message("user", "Reply with: OK")], max_output_tokens=16
        )
        try:
            out = gateway._call(route, req, 30.0)
            results.append(f"{tier}={route.model} ok ({out.text.strip()[:10]!r})")
        except providers.ProviderError as exc:
            results.append(f"{tier}={route.model} FAILED ({exc.code}: {exc})")
    return "; ".join(results)
