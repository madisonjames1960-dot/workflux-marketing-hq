"""Monid (monid.ai): each business uses its OWN key to find new leads.

Safety:
- The key is stored encrypted (connected_accounts.secret_encrypted) and never logged,
  returned or put in error messages. Only its last 4 characters are kept in plain text.
- Fixed host (no user-supplied addresses), no redirects, short timeouts.
- Monid's answers are untrusted data: only the fields we expect are kept, length-limited.
"""

from __future__ import annotations

import re

import httpx

BASE_URL = "https://api.monid.ai/v1"
KEY_PATTERN = re.compile(r"^monid_live_[A-Za-z0-9_\-]{8,200}$")

_transport: httpx.BaseTransport | None = None  # tests replace the network


class MonidError(RuntimeError):
    """A message that is safe to show the business owner (never contains the key)."""


def check_key_format(key: str) -> str:
    key = key.strip()
    if not KEY_PATTERN.match(key):
        raise ValueError("A Monid key starts with monid_live_ (copy it from app.monid.ai)")
    return key


def _client(key: str, timeout: float = 20.0) -> httpx.Client:
    return httpx.Client(
        base_url=BASE_URL,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "User-Agent": "WorkfluxMarketingHQ/1.0",
        },
        timeout=timeout,
        transport=_transport,
        follow_redirects=False,
    )


def _explain(resp: httpx.Response) -> MonidError:
    code = resp.status_code
    if code in (401, 403):
        return MonidError("Monid did not accept this key. Check it at app.monid.ai.")
    if code == 402:
        return MonidError("Your Monid balance is too low for this search.")
    if code == 429:
        return MonidError("You have used today's free Monid searches. Try again tomorrow.")
    if code in (408, 504):
        return MonidError("Monid took too long to answer. Try again.")
    if code >= 500:
        return MonidError("Monid is not answering right now. Try again later.")
    return MonidError(f"Monid refused the request (error {code}).")


def _request(key: str, method: str, path: str, **kw) -> httpx.Response:
    try:
        with _client(key) as c:
            resp = c.request(method, path, **kw)
    except httpx.TimeoutException:
        raise MonidError("Monid took too long to answer. Try again.") from None
    except httpx.HTTPError:
        raise MonidError("Could not reach Monid. Try again later.") from None
    if resp.status_code >= 300:
        raise _explain(resp)
    return resp


def verify_key(key: str) -> None:
    """Raise MonidError if Monid does not accept the key (uses no search credits)."""
    _request(key, "GET", "/auth/whoami")
