"""Read a suspicious page and score how much it looks like an attack on the brand.

Text only: the page's code never runs. Every point in the score has a written reason, so
people can see why something was marked High.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html.parser import HTMLParser


class _Reader(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self._in_title = False
        self._skip = 0
        self.text: list[str] = []
        self.links: list[str] = []
        self.password_field = False
        self.card_field = False
        self.form_actions: list[str] = []
        self.icons: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag in ("script", "style", "noscript"):
            self._skip += 1
        elif tag == "title":
            self._in_title = True
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag in ("img", "script") and a.get("src"):
            self.links.append(a["src"])
        elif tag == "link" and a.get("href"):
            self.links.append(a["href"])
            if "icon" in a.get("rel", "").lower():
                self.icons.append(a["href"])
        elif tag == "form":
            self.form_actions.append(a.get("action", ""))
        elif tag == "input":
            kind = a.get("type", "").lower()
            name = (a.get("name", "") + a.get("id", "") + a.get("autocomplete", "")).lower()
            if kind == "password":
                self.password_field = True
            if any(w in name for w in ("card", "cvv", "cvc", "ccnum", "cc-number", "pin")):
                self.card_field = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._skip:
            self._skip -= 1
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.text.append(data)


@dataclass
class Page:
    title: str
    text: str
    links: list[str]
    password_field: bool
    card_field: bool
    form_actions: list[str]
    words: set[str] = field(default_factory=set)
    text_hash: str = ""


def read_page(html: str) -> Page:
    r = _Reader()
    import contextlib

    with contextlib.suppress(Exception):  # broken HTML: keep whatever was read
        r.feed(html[:1_000_000])
    text = re.sub(r"\s+", " ", " ".join(r.text)).strip()[:20_000]
    words = set(re.findall(r"[a-z0-9]{3,}", text.lower()))
    return Page(
        title=re.sub(r"\s+", " ", r.title).strip()[:200],
        text=text,
        links=r.links[:500],
        password_field=r.password_field,
        card_field=r.card_field,
        form_actions=r.form_actions[:20],
        words=words,
        text_hash=hashlib.sha256(text.encode()).hexdigest(),
    )


def similarity(a: Page, b: Page) -> float:
    """Share of words in common (0 to 1)."""
    if not a.words or not b.words:
        return 0.0
    return round(len(a.words & b.words) / len(a.words | b.words), 2)


@dataclass
class Finding:
    score: int
    risk: str
    reasons: list[str]


def score(
    *,
    kind: str,
    registered: bool,
    online: bool,
    created: datetime | None,
    page: Page | None,
    original: Page | None,
    own_domains: list[str],
    keywords: list[str],
) -> Finding:
    pts, why = 0, []

    def add(n: int, reason: str) -> None:
        nonlocal pts
        pts += n
        why.append(reason)

    if kind == "lookalike_domain" and registered:
        add(20, "Someone registered an address that looks like yours")
    if kind == "certificate":
        add(20, "A new secure-site certificate uses your business name")
    if created and (datetime.now(UTC) - created).days <= 90:
        add(15, f"Registered recently ({created.date().isoformat()})")
    if online:
        add(10, "A website is live at this address")
    if page:
        hay = (page.title + " " + page.text).lower()
        if any(k and k in hay for k in keywords):
            add(15, "The page uses your business name")
        if original:
            sim = similarity(page, original)
            if sim >= 0.5:
                add(30, f"The page text is {int(sim * 100)}% the same as your website")
            elif sim >= 0.25:
                add(15, f"The page text is {int(sim * 100)}% like your website")
            if original.title and page.title and page.title.lower() == original.title.lower():
                add(15, "The page title is the same as your website's")
        if page.password_field or page.card_field:
            add(20, "The page asks for a password or card details")
        if any(any(d in link for d in own_domains) for link in page.links):
            add(10, "The page loads pictures or files from your real website")
    pts = min(pts, 100)
    risk = "high" if pts >= 60 else "medium" if pts >= 35 else "low"
    return Finding(pts, risk, why)
