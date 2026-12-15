"""Signed links in sent messages: unsubscribe, open pixel, click tracking, SMS webhooks.

A token carries the organisation and the row id, plus a signature made with the server's
secret key, so links cannot be guessed or changed. Click links also sign the exact target
address: the redirect only ever goes to a link that was really in the message.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import uuid
from urllib.parse import quote

from app.core.config import get_settings

_HREF_RE = re.compile(r'href="(https?://[^"]+)"')


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _sig(purpose: str, data: str) -> str:
    key = get_settings().secret_key.encode()
    return _b64(hmac.new(key, f"{purpose}:{data}".encode(), hashlib.sha256).digest()[:16])


def make(purpose: str, org_id: uuid.UUID, row_id: uuid.UUID) -> str:
    body = _b64(org_id.bytes + row_id.bytes)
    return f"{body}.{_sig(purpose, body)}"


def read(purpose: str, token: str) -> tuple[uuid.UUID, uuid.UUID] | None:
    """(organisation id, row id), or None if the token is not genuine."""
    if not token or len(token) > 120 or token.count(".") != 1:
        return None
    body, sig = token.split(".")
    if not hmac.compare_digest(sig, _sig(purpose, body)):
        return None
    try:
        raw = _unb64(body)
    except ValueError:
        return None
    if len(raw) != 32:
        return None
    return uuid.UUID(bytes=raw[:16]), uuid.UUID(bytes=raw[16:])


def base_url() -> str:
    return get_settings().app_base_url.rstrip("/")


def unsubscribe_page(token: str) -> str:
    return f"{base_url()}/u/{token}"


def unsubscribe_one_click(token: str) -> str:
    return f"{base_url()}/api/public/u/{token}"


def open_pixel(token: str) -> str:
    return f"{base_url()}/api/public/o/{token}.gif"


def link_sig(token: str, url: str) -> str:
    return _sig("click-url", f"{token}|{url}")


def click_url(token: str, url: str) -> str:
    return f"{base_url()}/api/public/c/{token}?u={quote(url, safe='')}&s={link_sig(token, url)}"


def track_links(html: str, token: str, keep: set[str]) -> str:
    """Send body links through the click counter (never the unsubscribe link)."""
    import html as _html

    def sub(m: re.Match) -> str:
        url = _html.unescape(m.group(1))
        if url in keep:
            return m.group(0)
        return f'href="{_html.escape(click_url(token, url))}"'

    return _HREF_RE.sub(sub, html)


def with_pixel(html: str, token: str) -> str:
    pixel = f'<img src="{open_pixel(token)}" width="1" height="1" alt="" style="display:none">'
    return html.replace("</body>", pixel + "</body>", 1)


def sms_inbound_url(org_id: uuid.UUID, account_id: uuid.UUID, provider: str) -> str:
    """Where the SMS company should send replies (so STOP replies are honoured)."""
    token = make("sms-inbound", org_id, account_id)
    kind = "twilio" if provider == "twilio" else "inbound"
    return f"{base_url()}/api/public/sms/{kind}/{token}"
