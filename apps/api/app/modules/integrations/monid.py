"""Monid (monid.ai): each business uses its OWN key to find new leads.

Safety:
- The key is stored encrypted (connected_accounts.secret_encrypted) and never logged,
  returned or put in error messages. Only its last 4 characters are kept in plain text.
- Fixed host (no user-supplied addresses), no redirects, time limits on every call.
- Monid's answers are untrusted data: only the fields we expect are kept, length-limited.
"""

from __future__ import annotations

import re

import httpx

from app.modules.crm.linkedin import normalize_or_none

BASE_URL = "https://api.monid.ai/v1"
KEY_PATTERN = re.compile(r"^monid_live_[A-Za-z0-9_\-]{8,200}$")

# Monid's free people search (confirmed with a real key on 2026-12-15). It answers in one
# go and takes about 70 seconds, so it runs as a background job with a long time limit.
SEARCH_PROVIDER = "sft"
SEARCH_ENDPOINT = "/free/people/search-by-description"
SEARCH_TIMEOUT = 150.0
MAX_PEOPLE = 10
_FIELD_MAX = 200

_transport: httpx.BaseTransport | None = None  # tests replace the network


class MonidError(RuntimeError):
    """A message that is safe to show the business owner (never contains the key).

    retry: a short problem on Monid's side that may pass on a new try.
    bad_key: Monid refused the key itself."""

    def __init__(self, message: str, *, retry: bool = False, bad_key: bool = False) -> None:
        super().__init__(message)
        self.retry = retry
        self.bad_key = bad_key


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
        return MonidError("Monid did not accept this key. Check it at app.monid.ai.", bad_key=True)
    if code == 402:
        return MonidError("Your Monid balance is too low for this search.")
    if code == 429:
        return MonidError("You have used today's free Monid searches. Try again tomorrow.")
    if code in (408, 504):
        return MonidError("Monid took too long to answer. Try again.")
    if code >= 500:
        return MonidError("Monid is not answering right now. Try again later.", retry=True)
    return MonidError(f"Monid refused the request (error {code}).")


def _request(key: str, method: str, path: str, timeout: float = 20.0, **kw) -> httpx.Response:
    try:
        with _client(key, timeout) as c:
            resp = c.request(method, path, **kw)
    except httpx.TimeoutException:
        raise MonidError("Monid took too long to answer. Try again.") from None
    except httpx.HTTPError:
        raise MonidError("Could not reach Monid. Try again later.", retry=True) from None
    if resp.status_code >= 300:
        raise _explain(resp)
    return resp


def verify_key(key: str) -> None:
    """Raise MonidError if Monid does not accept the key (uses no search credits)."""
    _request(key, "GET", "/auth/whoami")


def _text(value) -> str:
    if not isinstance(value, str):
        return ""
    # Plain one-line text only: drop control characters, squeeze spaces.
    clean = "".join(c if c.isprintable() else " " for c in value)
    return " ".join(clean.split())[:_FIELD_MAX]


def _clean_person(raw) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = _text(raw.get("name"))
    if not name:
        return None
    return {
        "name": name,
        "title": _text(raw.get("title")) or None,
        "company": _text(raw.get("company")) or None,
        "location": _text(raw.get("location")) or None,
        "linkedin_url": normalize_or_none(raw.get("linkedinUrl")),
    }


_RUN_PROBLEMS = {
    "FAILED": "Monid could not finish this search. Try again or describe the people differently.",
    "BLOCKED": "Monid blocked this search. Check the limits in your Monid account.",
    "STOPPED": "The search was stopped in Monid.",
    "TIMED_OUT": "Monid took too long to answer. Try again.",
}


def search_people(key: str, description: str, limit: int) -> list[dict]:
    """Find up to `limit` (1-10) people who match the description. Uses one of the
    workspace's free Monid searches. Returns name, title, company, location, LinkedIn."""
    resp = _request(
        key,
        "POST",
        "/run",
        timeout=SEARCH_TIMEOUT,
        json={
            "provider": SEARCH_PROVIDER,
            "endpoint": SEARCH_ENDPOINT,
            "input": {"body": {"description": description, "limit": limit}},
        },
    )
    try:
        data = resp.json()
    except ValueError:
        raise MonidError("Monid sent an answer we could not read. Try again.", retry=True) from None
    if not isinstance(data, dict):
        raise MonidError("Monid sent an answer we could not read. Try again.", retry=True)
    status = data.get("status")
    if status in _RUN_PROBLEMS:
        raise MonidError(_RUN_PROBLEMS[status])
    if status != "COMPLETED":
        raise MonidError("Monid did not finish this search. Try again.")
    provider = data.get("providerResponse")
    code = provider.get("httpStatus") if isinstance(provider, dict) else None
    if isinstance(code, int) and code >= 300:
        if code == 429:
            raise MonidError("You have used today's free Monid searches. Try again tomorrow.")
        if code >= 500:
            raise MonidError("Monid's people search is not answering. Try again later.", retry=True)
        raise MonidError(f"Monid's people search refused this search (error {code}).")
    output = data.get("output")
    people = output.get("people") if isinstance(output, dict) else None
    if not isinstance(people, list):
        return []
    found = [p for p in (_clean_person(x) for x in people[: MAX_PEOPLE * 2]) if p]
    return found[: min(limit, MAX_PEOPLE)]
