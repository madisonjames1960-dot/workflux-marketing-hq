"""LinkedIn profile links, always kept in one form so the same person is spotted twice.

https://LinkedIn.com/in/Ada-Obi/?trk=x  ->  https://www.linkedin.com/in/ada-obi
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

MAX_LENGTH = 300
_PATH = re.compile(r"^/[A-Za-z0-9\-_%./~]+$")


def normalize(url: str) -> str:
    """Return the link in its standard form, or raise ValueError with a plain message."""
    raw = (url or "").strip()
    if not raw:
        raise ValueError("Add a LinkedIn link")
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
    except ValueError:
        raise ValueError("This is not a LinkedIn link") from None
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or parts.username or parts.port:
        raise ValueError("This is not a LinkedIn link")
    if host != "linkedin.com" and not host.endswith(".linkedin.com"):
        raise ValueError("This is not a LinkedIn link")
    path = parts.path.rstrip("/").lower()
    if not path or not _PATH.match(path) or ".." in path:
        raise ValueError("This LinkedIn link is missing the profile part")
    out = "https://www.linkedin.com" + path
    if len(out) > MAX_LENGTH:
        raise ValueError("This LinkedIn link is too long")
    return out


def normalize_or_none(url) -> str | None:
    """For data from outside (Monid): a bad link is dropped, not an error."""
    if not isinstance(url, str):
        return None
    try:
        return normalize(url)
    except ValueError:
        return None
