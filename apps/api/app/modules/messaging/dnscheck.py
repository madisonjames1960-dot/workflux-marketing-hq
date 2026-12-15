"""Does a sending domain have the DNS settings that keep emails out of spam?

Reads public DNS only: MX (can receive replies), SPF (who may send for the domain),
DKIM (messages are signed) and DMARC (what receivers do with fakes).
"""

from __future__ import annotations

import re

import dns.exception
import dns.resolver

# DKIM records live under "<selector>._domainkey.<domain>". There is no way to list
# selectors, so we try the names the big providers use.
DKIM_SELECTORS = (
    "resend",
    "google",
    "default",
    "selector1",
    "selector2",
    "k1",
    "k2",
    "s1",
    "s2",
    "zoho",
    "zmail",
    "mail",
    "dkim",
    "smtp",
    "mailjet",
    "brevo",
    "mta",
    "pm",
    "mxvault",
)
DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")

_txt = None  # tests replace: callable(name) -> list[str]
_mx = None  # tests replace: callable(name) -> list[str]


def _resolver() -> dns.resolver.Resolver:
    r = dns.resolver.Resolver()
    r.lifetime = 4.0
    return r


def txt(name: str) -> list[str]:
    if _txt is not None:
        return _txt(name)
    try:
        return [
            b"".join(a.strings).decode(errors="replace") for a in _resolver().resolve(name, "TXT")
        ]
    except (dns.exception.DNSException, OSError):
        return []


def mx(name: str) -> list[str]:
    if _mx is not None:
        return _mx(name)
    try:
        return [a.exchange.to_text().rstrip(".") for a in _resolver().resolve(name, "MX")]
    except (dns.exception.DNSException, OSError):
        return []


def clean_domain(raw: str) -> str | None:
    d = (raw or "").strip().lower().rstrip(".")
    if "@" in d:
        d = d.rsplit("@", 1)[-1]
    return d if DOMAIN_RE.match(d) else None


def check(domain: str) -> dict:
    """Each check: ok (True/False/None = could not tell), what we found, and what to do."""
    items = []

    mxs = mx(domain)
    items.append(
        {
            "key": "mx",
            "label": "Can receive replies (MX)",
            "ok": bool(mxs),
            "found": ", ".join(mxs[:3]),
            "fix": "" if mxs else "Add an MX record so customers' replies reach you.",
        }
    )

    spf = [t for t in txt(domain) if t.lower().startswith("v=spf1")]
    items.append(
        {
            "key": "spf",
            "label": "Allowed senders (SPF)",
            "ok": len(spf) == 1,
            "found": spf[0] if spf else "",
            "fix": (
                ""
                if len(spf) == 1
                else "You have more than one SPF record; merge them into one."
                if spf
                else "Add the SPF (TXT) record your email provider gives you."
            ),
        }
    )

    dkim_found = None
    for sel in DKIM_SELECTORS:
        recs = [t for t in txt(f"{sel}._domainkey.{domain}") if "p=" in t]
        if recs:
            dkim_found = sel
            break
    items.append(
        {
            "key": "dkim",
            "label": "Signed emails (DKIM)",
            "ok": True if dkim_found else None,
            "found": f"selector “{dkim_found}”" if dkim_found else "",
            "fix": (
                ""
                if dkim_found
                else "We could not find a DKIM record under the usual names. If your provider "
                "gave you one, it may use a different name; otherwise add it."
            ),
        }
    )

    dmarc = [t for t in txt(f"_dmarc.{domain}") if t.lower().startswith("v=dmarc1")]
    policy = ""
    if dmarc:
        m = re.search(r"\bp=(\w+)", dmarc[0], re.I)
        policy = (m.group(1) if m else "").lower()
    items.append(
        {
            "key": "dmarc",
            "label": "Protection from fakes (DMARC)",
            "ok": bool(dmarc),
            "found": dmarc[0] if dmarc else "",
            "fix": (
                "Your DMARC policy is “none”: good for a start; later change it to "
                "“quarantine” so fakes go to spam."
                if policy == "none"
                else ""
                if dmarc
                else "Add a DMARC (TXT) record at _dmarc."
                + domain
                + ", for example: v=DMARC1; p=none; rua=mailto:you@"
                + domain
            ),
        }
    )
    score = sum(1 for i in items if i["ok"])
    return {"domain": domain, "items": items, "passed": score, "total": len(items)}
