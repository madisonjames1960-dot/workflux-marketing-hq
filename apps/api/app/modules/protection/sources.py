"""Where the Digital Supervisor looks. All free, public sources:

- DNS: is an address registered and pointing somewhere?
- Certificate Transparency (crt.sh): new secure-site certificates that use the brand name.
- RDAP: when an address was registered, by which registrar, and its abuse contact.
- The page itself: fetched like a normal visitor, read as text; its code never runs.

Safety: only public internet addresses are contacted (never private or local networks),
redirects are checked hop by hop, downloads are capped, timeouts are short.
"""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import dns.exception
import dns.resolver
import httpx

log = logging.getLogger(__name__)

USER_AGENT = "Mozilla/5.0 (compatible; WorkfluxBrandProtection/1.0)"
MAX_PAGE_BYTES = 1_000_000

# Tests replace these.
_transport: httpx.BaseTransport | None = None
_resolve = None  # callable(domain) -> list[str] of IPs


class SourceError(RuntimeError):
    pass


def resolve(domain: str) -> list[str]:
    """IP addresses of a domain ([] = not registered or not pointing anywhere)."""
    if _resolve is not None:
        return _resolve(domain)
    r = dns.resolver.Resolver()
    r.lifetime = 4.0
    ips: list[str] = []
    for rtype in ("A", "AAAA"):
        try:
            ips += [a.to_text() for a in r.resolve(domain, rtype)]
        except (dns.exception.DNSException, OSError):
            continue
    return ips


def is_public(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return not (
        a.is_private
        or a.is_loopback
        or a.is_link_local
        or a.is_reserved
        or a.is_multicast
        or a.is_unspecified
    )


def _client(timeout: float = 10.0) -> httpx.Client:
    return httpx.Client(
        timeout=timeout,
        transport=_transport,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )


@dataclass
class Fetched:
    url: str
    status: int
    html: str


def fetch_page(domain: str) -> Fetched | None:
    """The home page of a domain (https first, then http), or None if nothing answers."""
    for start in (f"https://{domain}/", f"http://{domain}/"):
        try:
            return _fetch(start)
        except SourceError:
            continue
    return None


def _fetch(url: str) -> Fetched:
    with _client() as c:
        for _ in range(4):  # the page plus up to 3 redirects
            parts = urlsplit(url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise SourceError("bad address")
            ips = resolve(parts.hostname)
            if not ips or not all(is_public(ip) for ip in ips):
                raise SourceError("not a public address")
            try:
                with c.stream("GET", url) as r:
                    if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
                        url = urljoin(url, r.headers["location"])
                        continue
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_PAGE_BYTES:
                            break
                    return Fetched(
                        url=url,
                        status=r.status_code,
                        html=body[:MAX_PAGE_BYTES].decode("utf-8", "replace"),
                    )
            except httpx.HTTPError as exc:
                raise SourceError("no answer") from exc
    raise SourceError("too many redirects")


def certificate_domains(keyword: str, days: int = 30) -> list[str]:
    """Domains in certificates issued in the last `days` days whose names contain `keyword`.
    Raises SourceError if the certificate search is unavailable (it is a free service)."""
    try:
        with _client(30.0) as c:
            r = c.get(
                "https://crt.sh/",
                params={"q": f"%{keyword}%", "output": "json", "exclude": "expired"},
            )
    except httpx.HTTPError as exc:
        raise SourceError("certificate search did not answer") from exc
    if r.status_code != 200:
        raise SourceError(f"certificate search answered {r.status_code}")
    try:
        rows = r.json()
    except ValueError as exc:
        raise SourceError("certificate search sent an unreadable answer") from exc
    cutoff = datetime.now(UTC).timestamp() - days * 86400
    found: set[str] = set()
    for row in rows[:5000] if isinstance(rows, list) else []:
        try:
            issued = datetime.fromisoformat(str(row.get("not_before", ""))[:19])
        except ValueError:
            continue
        if issued.replace(tzinfo=UTC).timestamp() < cutoff:
            continue
        for name in str(row.get("name_value", "")).lower().split("\n"):
            name = name.strip().lstrip("*.").rstrip(".")
            if name and " " not in name and "." in name:
                found.add(name)
    return sorted(found)[:500]


@dataclass
class Registration:
    created: datetime | None = None
    expires: datetime | None = None
    registrar: str | None = None
    abuse_email: str | None = None


def registration(domain: str) -> Registration:
    """Public registration record (RDAP). Empty when the registry offers none."""
    url = f"https://rdap.org/domain/{domain}"
    try:
        with _client(15.0) as c:
            for _ in range(3):
                r = c.get(url)
                if r.status_code in (301, 302, 303, 307, 308) and "location" in r.headers:
                    url = urljoin(url, r.headers["location"])
                    if not url.startswith("https://"):
                        return Registration()
                    continue
                break
    except httpx.HTTPError:
        return Registration()
    if r.status_code != 200:
        return Registration()
    try:
        data = r.json()
    except ValueError:
        return Registration()
    reg = Registration()
    for ev in data.get("events", []) or []:
        action = ev.get("eventAction")
        if action not in ("registration", "expiration"):
            continue
        try:
            when = datetime.fromisoformat(str(ev["eventDate"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        if action == "registration":
            reg.created = when
        else:
            reg.expires = when
    for ent in data.get("entities", []) or []:
        if "registrar" in (ent.get("roles") or []):
            reg.registrar = _vcard(ent, "fn")
            for sub in ent.get("entities", []) or []:
                if "abuse" in (sub.get("roles") or []):
                    reg.abuse_email = _vcard(sub, "email")
    return reg


def _vcard(entity: dict, field: str) -> str | None:
    try:
        for item in entity["vcardArray"][1]:
            if item[0] == field:
                return str(item[3])[:200]
    except (KeyError, IndexError, TypeError):
        return None
    return None
