"""Sending content out: signed webhooks (Zapier, Make, n8n, your own server) and Facebook Pages.

Safety:
- Webhook addresses must be https and must not point at private, local or cloud-metadata
  addresses (checked when saved AND again just before every send, after DNS lookup).
- No redirects are followed; short timeouts; response bodies are never stored.
- Secrets (webhook signing secret, page tokens) are stored encrypted and never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import socket
import time
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings

_transport: httpx.BaseTransport | None = None  # tests replace the network
_resolver = socket.getaddrinfo  # tests replace DNS


class PublishError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


def check_public_https_url(url: str) -> str:
    """Return the URL if it is a public https address, else raise ValueError."""
    parts = urlsplit(url.strip())
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("The address must start with https://")
    if parts.username or parts.password:
        raise ValueError("The address must not contain a user name or password")
    host = parts.hostname
    if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("Local addresses are not allowed")
    try:
        infos = _resolver(host, parts.port or 443, proto=socket.IPPROTO_TCP)
    except OSError:
        raise ValueError("This address could not be found") from None
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise ValueError("Private or local network addresses are not allowed")
    return url.strip()


def _client(timeout: float = 10.0) -> httpx.Client:
    return httpx.Client(timeout=timeout, transport=_transport, follow_redirects=False)


def sign(secret: str, body: bytes, timestamp: str) -> str:
    mac = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def send_webhook(url: str, secret: str, payload: dict) -> str:
    try:
        check_public_https_url(url)
    except ValueError as exc:
        raise PublishError(str(exc), retryable=False) from None
    body = json.dumps(payload, separators=(",", ":"), default=str).encode()
    ts = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "WorkfluxMarketingHQ/1.0",
        "X-Workflux-Timestamp": ts,
        "X-Workflux-Signature": sign(secret, body, ts),
    }
    try:
        with _client() as c:
            r = c.post(url, content=body, headers=headers)
    except httpx.TimeoutException:
        raise PublishError("The webhook took too long to answer", retryable=True) from None
    except httpx.HTTPError:
        raise PublishError("Could not reach the webhook address", retryable=True) from None
    if 300 <= r.status_code < 400:
        raise PublishError(
            "The webhook tried to redirect; redirects are not followed", retryable=False
        )
    if r.status_code >= 500 or r.status_code == 429:
        raise PublishError(f"The webhook answered with an error ({r.status_code})", retryable=True)
    if r.status_code >= 400:
        raise PublishError(f"The webhook refused it ({r.status_code})", retryable=False)
    return f"http-{r.status_code}"


# --- Facebook Pages ------------------------------------------------------------------------


def graph_url(path: str) -> str:
    return f"https://graph.facebook.com/{get_settings().meta_graph_version}/{path.lstrip('/')}"


def meta_ready() -> bool:
    s = get_settings()
    return bool(s.meta_app_id and s.meta_app_secret and s.api_public_url)


def _graph(method: str, path: str, **kwargs) -> dict:
    try:
        with _client(20.0) as c:
            r = c.request(method, graph_url(path), **kwargs)
    except httpx.HTTPError:
        raise PublishError("Could not reach Facebook", retryable=True) from None
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400 or "error" in data:
        err = data.get("error") or {}
        code = err.get("code")
        # 190 = token expired/revoked; 10/200 = permission problems: reconnect needed.
        retry = r.status_code >= 500 or code in (1, 2, 4, 17, 341)
        msg = (
            "Facebook needs you to reconnect the page"
            if code in (190, 10, 200)
            else "Facebook refused the request"
        )
        raise PublishError(msg, retryable=retry)
    return data


def facebook_exchange_code(code: str, redirect_uri: str) -> str:
    s = get_settings()
    data = _graph(
        "GET",
        "oauth/access_token",
        params={
            "client_id": s.meta_app_id,
            "client_secret": s.meta_app_secret,
            "redirect_uri": redirect_uri,
            "code": code,
        },
    )
    return data["access_token"]


def facebook_pages(user_token: str) -> list[dict]:
    data = _graph(
        "GET",
        "me/accounts",
        params={"fields": "id,name,access_token", "limit": 50},
        headers={"Authorization": f"Bearer {user_token}"},
    )
    return [p for p in data.get("data", []) if p.get("id") and p.get("access_token")]


def facebook_post(page_id: str, page_token: str, message: str) -> str:
    data = _graph(
        "POST",
        f"{page_id}/feed",
        data={"message": message},
        headers={"Authorization": f"Bearer {page_token}"},
    )
    return str(data.get("id", ""))
