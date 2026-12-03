"""Talking to AI providers. One small adapter per provider, all with the same shape.

Adapters never log or return API keys, prompts or answers in error messages.
"""

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

import httpx

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
OPENAI_URL = "https://api.openai.com/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta"

# Tests replace this with httpx.MockTransport. Production uses the real network.
_transport: httpx.BaseTransport | None = None


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class ChatRequest:
    messages: Sequence[Message]
    system: str = ""
    max_output_tokens: int = 1000
    temperature: float | None = None


@dataclass(frozen=True)
class ChatResult:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    finish_reason: str = ""
    raw_usage: dict = field(default_factory=dict)


class ProviderError(Exception):
    """A provider call failed. `retryable` = worth trying again (rate limit, outage, timeout)."""

    def __init__(self, code: str, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


def _client(timeout: float) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=_transport, follow_redirects=False)


def _post(url: str, *, headers: dict, payload: dict, timeout: float) -> dict:
    try:
        with _client(timeout) as client:
            resp = client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise ProviderError("timeout", "The AI provider took too long", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise ProviderError("network", "Could not reach the AI provider", retryable=True) from exc
    if resp.status_code == 429:
        raise ProviderError("rate_limited", "The AI provider is busy (rate limit)", retryable=True)
    if resp.status_code in (401, 403):
        raise ProviderError("auth", "The AI provider rejected the API key", retryable=False)
    if resp.status_code >= 500:
        raise ProviderError(
            f"provider_{resp.status_code}", "The AI provider had a problem", retryable=True
        )
    if resp.status_code >= 400:
        raise ProviderError(
            f"bad_request_{resp.status_code}",
            "The AI provider refused the request",
            retryable=False,
        )
    try:
        return resp.json()
    except ValueError as exc:
        raise ProviderError("bad_response", "Unreadable answer from AI", retryable=True) from exc


def anthropic_complete(req: ChatRequest, *, model: str, api_key: str, timeout: float) -> ChatResult:
    payload: dict = {
        "model": model,
        "max_tokens": req.max_output_tokens,
        "messages": [{"role": m.role, "content": m.content} for m in req.messages],
    }
    if req.system:
        payload["system"] = req.system
    if req.temperature is not None:
        payload["temperature"] = req.temperature
    data = _post(
        ANTHROPIC_URL,
        headers={"x-api-key": api_key, "anthropic-version": ANTHROPIC_VERSION},
        payload=payload,
        timeout=timeout,
    )
    try:
        text = "".join(b.get("text", "") for b in data["content"] if b.get("type") == "text")
        usage = data["usage"]
        return ChatResult(
            text=text,
            input_tokens=int(usage.get("input_tokens", 0)),
            output_tokens=int(usage.get("output_tokens", 0)),
            model=data.get("model", model),
            finish_reason=str(data.get("stop_reason") or ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("bad_response", "Unexpected answer shape", retryable=False) from exc


def openai_complete(req: ChatRequest, *, model: str, api_key: str, timeout: float) -> ChatResult:
    messages = [{"role": "system", "content": req.system}] if req.system else []
    messages += [{"role": m.role, "content": m.content} for m in req.messages]
    payload: dict = {
        "model": model,
        "messages": messages,
        "max_completion_tokens": req.max_output_tokens,
    }
    if req.temperature is not None:
        payload["temperature"] = req.temperature
    data = _post(
        OPENAI_URL,
        headers={"Authorization": f"Bearer {api_key}"},
        payload=payload,
        timeout=timeout,
    )
    try:
        choice = data["choices"][0]
        usage = data["usage"]
        return ChatResult(
            text=choice["message"].get("content") or "",
            input_tokens=int(usage.get("prompt_tokens", 0)),
            output_tokens=int(usage.get("completion_tokens", 0)),
            model=data.get("model", model),
            finish_reason=str(choice.get("finish_reason") or ""),
        )
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProviderError("bad_response", "Unexpected answer shape", retryable=False) from exc


def ollama_complete(
    req: ChatRequest, *, model: str, base_url: str, api_key: str | None, timeout: float
) -> ChatResult:
    messages = [{"role": "system", "content": req.system}] if req.system else []
    messages += [{"role": m.role, "content": m.content} for m in req.messages]
    options: dict = {"num_predict": req.max_output_tokens}
    if req.temperature is not None:
        options["temperature"] = req.temperature
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    data = _post(
        base_url.rstrip("/") + "/api/chat",
        headers=headers,
        payload={"model": model, "messages": messages, "stream": False, "options": options},
        timeout=timeout,
    )
    try:
        return ChatResult(
            text=data["message"].get("content") or "",
            input_tokens=int(data.get("prompt_eval_count", 0)),
            output_tokens=int(data.get("eval_count", 0)),
            model=data.get("model", model),
            finish_reason=str(data.get("done_reason") or ""),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderError("bad_response", "Unexpected answer shape", retryable=False) from exc


GEMINI_BLOCKED = ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION")


def gemini_complete(req: ChatRequest, *, model: str, api_key: str, timeout: float) -> ChatResult:
    """Google Gemini (REST). The key goes in a header, never in the address."""
    config: dict = {"maxOutputTokens": req.max_output_tokens}
    if req.temperature is not None:
        config["temperature"] = req.temperature
    payload: dict = {
        "contents": [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in req.messages
        ],
        "generationConfig": config,
    }
    if req.system:
        payload["systemInstruction"] = {"parts": [{"text": req.system}]}
    data = _post(
        f"{GEMINI_URL}/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        payload=payload,
        timeout=timeout,
    )
    if (data.get("promptFeedback") or {}).get("blockReason"):
        raise ProviderError(
            "blocked", "The AI provider refused this for safety reasons", retryable=False
        )
    try:
        first = data["candidates"][0]
        finish = str(first.get("finishReason") or "")
        if finish in GEMINI_BLOCKED:
            raise ProviderError(
                "blocked", "The AI provider stopped the answer for safety reasons", retryable=False
            )
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        usage = data.get("usageMetadata") or {}
        return ChatResult(
            text=text,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            # Gemini bills "thinking" tokens as output.
            output_tokens=int(usage.get("candidatesTokenCount", 0))
            + int(usage.get("thoughtsTokenCount", 0)),
            model=data.get("modelVersion", model),
            finish_reason=finish,
        )
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ProviderError("bad_response", "Unexpected answer shape", retryable=True) from exc


PRACTICE_MODEL = "practice-v1"
PRACTICE_PREFIX = "[Practice answer — no real AI was used]"


def estimate_tokens(text: str) -> int:
    """Rough count (about 4 characters per token). Used for budgets and the practice provider."""
    return max(1, math.ceil(len(text) / 4)) if text else 0


def practice_complete(req: ChatRequest) -> ChatResult:
    """Fixed, clearly labelled answer. Same question -> same answer, so tests are stable."""
    prompt = req.system + "\n".join(m.content for m in req.messages)
    digest = hashlib.sha256(prompt.encode()).hexdigest()[:8]
    last = req.messages[-1].content if req.messages else ""
    preview = " ".join(last.split())[:120]
    text = (
        f'{PRACTICE_PREFIX} Received {len(req.messages)} message(s) about: "{preview}" ({digest})'
    )
    words = text.split()
    limit = max(1, req.max_output_tokens)
    if estimate_tokens(text) > limit:
        text = " ".join(words[: max(1, limit * 3 // 4)])
    return ChatResult(
        text=text,
        input_tokens=estimate_tokens(prompt),
        output_tokens=estimate_tokens(text),
        model=PRACTICE_MODEL,
        finish_reason="end",
    )
