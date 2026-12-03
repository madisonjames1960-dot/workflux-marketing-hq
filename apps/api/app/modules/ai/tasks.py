"""AI tasks (job handlers). Phase 3 ships one, to prove the whole path end to end:
the Brand Manager reviews the brand and suggests improvements. Phase 4 adds the AI employees."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.modules.ai import gateway
from app.modules.ai.context import BASE_RULES, Scope, brand_context, data_block
from app.modules.ai.jobs import JobInputError, handler
from app.modules.ai.providers import AIError

BRAND_REVIEW_SHAPE = {
    "tagline_options": "list of 3 short taglines (max 8 words each)",
    "mission": "one or two sentences",
    "positioning": "one or two sentences on what makes them different",
    "values": "list of 3 to 5 single words or short phrases",
    "tone_do": "list of 3 to 6 short writing rules",
    "tone_dont": "list of 3 to 6 short things to avoid",
    "missing_information": "list of facts the business should add to get better marketing",
    "summary": "2 or 3 sentences of feedback on the current brand",
}
# Full-text search words ("or" = any of them) for picking relevant approved knowledge.
KNOWLEDGE_QUERY = "brand or values or mission or story or about or customers or tone"
LIST_FIELDS = ("tagline_options", "values", "tone_do", "tone_dont", "missing_information")
TEXT_FIELDS = ("mission", "positioning", "summary")


def parse_json_object(text: str) -> dict:
    """Read a JSON object from the model's answer (tolerates ``` fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        cleaned = cleaned[cleaned.find("{") :]
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise AIError(
            "The AI answer was not in the expected format", code="bad_output", retryable=True
        )
    try:
        value = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        raise AIError(
            "The AI answer was not in the expected format", code="bad_output", retryable=True
        ) from None
    if not isinstance(value, dict):
        raise AIError(
            "The AI answer was not in the expected format", code="bad_output", retryable=True
        )
    return value


def _clean_review(raw: dict) -> dict:
    """Keep only expected fields, as plain strings with sane lengths."""
    out: dict = {}
    for f in LIST_FIELDS:
        items = raw.get(f) or []
        if isinstance(items, str):
            items = [items]
        out[f] = [str(x).strip()[:200] for x in items if str(x).strip()][:8]
    for f in TEXT_FIELDS:
        out[f] = str(raw.get(f) or "").strip()[:1500]
    return out


@handler("brand_review")
def brand_review(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    focus = str(payload.get("focus") or "").strip()[:500]
    if len(payload) > 1 or (payload and "focus" not in payload):
        raise JobInputError("Unexpected input")
    system = (
        BASE_RULES
        + """

Your role: Brand Manager. Review the business's brand and suggest improvements that fit
the business profile. Reply with one JSON object only, with exactly these keys:
"""
        + json.dumps(BRAND_REVIEW_SHAPE, indent=2)
    )
    prompt = brand_context(db, scope, query=KNOWLEDGE_QUERY)
    if focus:
        prompt += "\n\n" + data_block("request from the business owner", focus)
    prompt += "\n\nReturn the JSON object now."
    result = gateway.generate(
        db,
        gateway.Caller(scope.organization.id, scope.workspace.id, user_id),
        feature="brand_review",
        system=system,
        prompt=prompt,
        tier="quality",
        max_output_tokens=2048,
        temperature=0.6,
        json_output=True,
    )
    review = _clean_review(parse_json_object(result.text))
    review["model"] = result.model
    return review
