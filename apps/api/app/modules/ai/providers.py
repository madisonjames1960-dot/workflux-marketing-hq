"""AI providers. Each one turns a request into an answer, or raises AIError.

Rules:
- Exactly one provider is used per request; there is no silent switch to another one.
- API keys go in headers, never in URLs or logs. Error messages never include the key.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Protocol

import httpx


class AIError(RuntimeError):
    """A provider failure, with a message that is safe to show to users."""

    def __init__(self, message: str, *, code: str = "provider_error", retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


@dataclass
class AIRequest:
    system: str
    prompt: str
    model: str
    max_output_tokens: int = 1024
    temperature: float = 0.7
    json_output: bool = False


@dataclass
class AIResult:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    finish_reason: str
    latency_ms: int
    raw_meta: dict = field(default_factory=dict)


class Provider(Protocol):
    name: str

    def generate(self, req: AIRequest) -> AIResult: ...
    def list_models(self) -> list[str]: ...


class GeminiProvider:
    """Google Gemini over its REST API (no extra SDK needed)."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        timeout: float,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
            timeout=httpx.Timeout(timeout, connect=10),
            transport=transport,
        )

    def _post(self, path: str, body: dict) -> dict:
        try:
            r = self._client.post(path, json=body)
        except httpx.TimeoutException:
            raise AIError(
                "The AI service took too long to answer", code="timeout", retryable=True
            ) from None
        except httpx.HTTPError:
            raise AIError(
                "Could not reach the AI service", code="network", retryable=True
            ) from None
        return self._check(r)

    @staticmethod
    def _check(r: httpx.Response) -> dict:
        if r.status_code == 429:
            raise AIError(
                "The AI service is busy (rate limit). Please try again shortly.",
                code="rate_limited",
                retryable=True,
            )
        if r.status_code in (401, 403):
            raise AIError(
                "The AI service rejected our key. The account owner must check it.", code="auth"
            )
        if r.status_code == 404:
            raise AIError(
                "The AI model is not available. Check AI_MODEL settings.", code="model_not_found"
            )
        if r.status_code >= 500:
            raise AIError(
                "The AI service had a problem. Please try again.", code="upstream", retryable=True
            )
        if r.status_code >= 400:
            raise AIError("The AI service refused the request.", code="bad_request")
        try:
            return r.json()
        except ValueError:
            raise AIError(
                "The AI service sent an unreadable answer", code="bad_response", retryable=True
            ) from None

    def generate(self, req: AIRequest) -> AIResult:
        config: dict = {"maxOutputTokens": req.max_output_tokens, "temperature": req.temperature}
        if req.json_output:
            config["responseMimeType"] = "application/json"
        body = {
            "systemInstruction": {"parts": [{"text": req.system}]},
            "contents": [{"role": "user", "parts": [{"text": req.prompt}]}],
            "generationConfig": config,
        }
        started = time.monotonic()
        data = self._post(f"/models/{req.model}:generateContent", body)
        latency = int((time.monotonic() - started) * 1000)

        block = (data.get("promptFeedback") or {}).get("blockReason")
        if block:
            raise AIError("The AI service refused this request for safety reasons.", code="blocked")
        candidates = data.get("candidates") or []
        if not candidates:
            raise AIError("The AI service returned no answer", code="empty", retryable=True)
        first = candidates[0]
        finish = first.get("finishReason", "STOP")
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if finish in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise AIError("The AI service stopped the answer for safety reasons.", code="blocked")
        if not text.strip():
            raise AIError("The AI service returned an empty answer", code="empty", retryable=True)
        usage = data.get("usageMetadata") or {}
        return AIResult(
            text=text,
            model=data.get("modelVersion") or req.model,
            input_tokens=int(usage.get("promptTokenCount", 0)),
            output_tokens=int(usage.get("candidatesTokenCount", 0))
            + int(usage.get("thoughtsTokenCount", 0)),
            finish_reason=finish,
            latency_ms=latency,
        )

    def list_models(self) -> list[str]:
        try:
            r = self._client.get("/models", params={"pageSize": 200})
        except httpx.HTTPError:
            raise AIError("Could not reach the AI service", code="network") from None
        data = self._check(r)
        return [m.get("name", "").removeprefix("models/") for m in data.get("models", [])]
