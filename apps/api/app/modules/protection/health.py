"""Website Health Check: safe, read-only checks of the business's own website and domain.

Everything here only reads what any visitor or email server can see: public domain records
(RDAP, DNS), the website's security certificate, and a handful of ordinary page requests.
No attack-style testing (no password guessing, no form tampering, no scanning of ports).

Checks
- Domain: when the domain name expires (public registry record, or a date the owner types).
- Security certificate (SSL): valid, matches the name, and when it expires.
- HTTPS: plain http:// sends visitors to https://; HSTS tells browsers to always use https.
- Security headers: protection against clickjacking, content sniffing and script injection.
- Email: MX, SPF, DKIM, DMARC (keeps your emails out of spam, stops fakes in your name).
- Exposed files: a few files that should never be public (.env, .git, backups, phpinfo).
  Each is only reported when the content proves it (not just because the page answered).
- Software versions: server and CMS versions shown to the world.
- Cookies: Secure / HttpOnly / SameSite on cookies the home page sets.
- Mixed content: http:// scripts or images on an https page.
"""

from __future__ import annotations

import math
import re
import socket
import ssl
from dataclasses import dataclass, field
from datetime import UTC, datetime

import httpx

from app.modules.messaging import dnscheck
from app.modules.protection import sources

MAX_BYTES = 500_000
PROBE_BYTES = 4_096

_tls_probe = None  # tests replace: callable(domain, ip) -> TlsInfo


@dataclass
class TlsInfo:
    expires: datetime | None = None
    issuer: str = ""
    error: str | None = None  # plain reason when the certificate is not trusted


@dataclass
class Page:
    status: int
    headers: httpx.Headers
    body: bytes
    cookies: list[str] = field(default_factory=list)


def _item(key, group, label, status, found="", fix="", severity="medium") -> dict:
    return {
        "key": key,
        "group": group,
        "label": label,
        "status": status,  # good | warn | bad | unknown
        "found": found[:300],
        "fix": fix,
        "severity": severity,  # high | medium | low
    }


# --- Network (every address is checked to be public first) -----------------------------------


def _public_ip(domain: str) -> str | None:
    ips = sources.resolve(domain)
    if not ips or not all(sources.is_public(ip) for ip in ips):
        return None
    return ips[0]


def _get(url: str, limit: int = MAX_BYTES) -> Page | None:
    """One request, no redirects followed, at most `limit` bytes read."""
    host = httpx.URL(url).host
    if not _public_ip(host):
        return None
    try:
        with sources._client(10.0) as c, c.stream("GET", url) as r:
            body = b""
            for chunk in r.iter_bytes():
                body += chunk
                if len(body) >= limit:
                    break
            return Page(r.status_code, r.headers, body[:limit], r.headers.get_list("set-cookie"))
    except httpx.HTTPError:
        return None


def tls_info(domain: str, ip: str) -> TlsInfo:
    if _tls_probe is not None:
        return _tls_probe(domain, ip)
    ctx = ssl.create_default_context()
    try:
        with socket.create_connection((ip, 443), timeout=8) as raw:
            with ctx.wrap_socket(raw, server_hostname=domain) as s:
                cert = s.getpeercert()
    except ssl.SSLCertVerificationError as exc:
        reason = (exc.verify_message or "").lower()
        if "expired" in reason:
            msg = "The certificate has expired."
        elif "hostname" in reason or "ip address mismatch" in reason:
            msg = f"The certificate is not made for {domain}."
        elif "self" in reason or "issuer" in reason:
            msg = "The certificate is not from a trusted provider (self-signed)."
        else:
            msg = "Browsers do not trust this certificate."
        return TlsInfo(error=msg)
    except (OSError, ssl.SSLError):
        return TlsInfo(error="The website does not answer securely (https) on port 443.")
    expires = datetime.fromtimestamp(ssl.cert_time_to_seconds(cert["notAfter"]), UTC)
    issuer = dict(x[0] for x in cert.get("issuer", ())).get("organizationName", "")
    return TlsInfo(expires=expires, issuer=issuer)


# --- The checks --------------------------------------------------------------------------------

SECURITY_HEADERS = (
    (
        "x-content-type-options",
        "Content sniffing protection",
        "Add the header X-Content-Type-Options: nosniff.",
        "low",
    ),
    (
        "referrer-policy",
        "Referrer policy",
        "Add Referrer-Policy: strict-origin-when-cross-origin so your page addresses are not "
        "shared with other sites.",
        "low",
    ),
    (
        "permissions-policy",
        "Permissions policy",
        "Add a Permissions-Policy header to switch off camera, microphone and location "
        "access you do not use.",
        "low",
    ),
)

# (path, what it is, how to recognise the real thing)
EXPOSED = (
    (
        "/.env",
        "Settings file (.env) with passwords or keys",
        re.compile(rb"^\s*[A-Z][A-Z0-9_]{2,}\s*=", re.M),
    ),
    ("/.git/HEAD", "Your website's source code history (.git)", re.compile(rb"^ref: refs/")),
    ("/.git/config", "Your website's source code settings (.git)", re.compile(rb"\[core\]")),
    ("/phpinfo.php", "PHP information page", re.compile(rb"phpinfo\(\)|PHP Version", re.I)),
    ("/info.php", "PHP information page", re.compile(rb"phpinfo\(\)|PHP Version", re.I)),
    ("/server-status", "Apache server status page", re.compile(rb"Apache Server Status", re.I)),
    ("/.DS_Store", "Mac folder listing (.DS_Store)", re.compile(rb"\x00\x00\x00\x01Bud1")),
    ("/wp-config.php.bak", "WordPress settings backup", re.compile(rb"DB_PASSWORD")),
    ("/backup.sql", "Database backup", re.compile(rb"(CREATE TABLE|INSERT INTO)", re.I)),
)

VERSION_RE = re.compile(r"\d+\.\d+")
GENERATOR_RE = re.compile(
    rb"<meta[^>]+name=[\"']generator[\"'][^>]+content=[\"']([^\"']{1,80})[\"']", re.I
)
MIXED_RE = re.compile(rb"<(?:script|img|iframe|link)[^>]+(?:src|href)=[\"']http://[^\"']+", re.I)


def days_left(when: datetime | None) -> int | None:
    """Whole days until `when`, counted the way people do (a date 200 days away is 200)."""
    if when is None:
        return None
    secs = (when - datetime.now(UTC)).total_seconds()
    return math.ceil(secs / 86400) if secs >= 0 else -math.ceil(-secs / 86400)


def _expiry_item(key: str, label: str, when: datetime | None, renew: str, source: str = ""):
    days = days_left(when)
    if when is None:
        return None
    found = f"Expires {when:%d %b %Y} ({days} days){source}"
    if days < 0:
        return _item(key, "Domain and certificate", label, "bad", found, renew, "high")
    if days <= 30:
        return _item(key, "Domain and certificate", label, "bad", found, renew, "high")
    if days <= 60:
        return _item(key, "Domain and certificate", label, "warn", found, renew, "medium")
    return _item(key, "Domain and certificate", label, "good", found)


@dataclass
class Result:
    items: list[dict]
    score: int
    domain_expires_at: datetime | None  # from the public registry record only
    ssl_expires_at: datetime | None


def check(domain: str, manual_expiry: datetime | None = None) -> Result:
    items: list[dict] = []
    ip = _public_ip(domain)

    # Domain expiry
    reg = sources.registration(domain)
    expires = reg.expires
    if expires:
        items.append(
            _expiry_item(
                "domain_expiry",
                "Domain name renewal",
                expires,
                "Renew your domain with your registrar (and turn on auto-renew) before it "
                "expires, or someone else can buy it.",
            )
        )
    elif manual_expiry:
        items.append(
            _expiry_item(
                "domain_expiry",
                "Domain name renewal",
                manual_expiry,
                "Renew your domain with your registrar before it expires.",
                " — date you entered",
            )
        )
    else:
        items.append(
            _item(
                "domain_expiry",
                "Domain and certificate",
                "Domain name renewal",
                "unknown",
                "Your domain registry does not publish the expiry date.",
                "Type the expiry date from your registrar’s account so we can remind you.",
                "medium",
            )
        )

    if ip is None:
        items.append(
            _item(
                "reachable",
                "Website security",
                "Website online",
                "bad",
                "This domain does not point to a public website.",
                "Check the domain’s DNS (A record) with your web host.",
                "high",
            )
        )
        ssl_expires = None
    else:
        tls = tls_info(domain, ip)
        ssl_expires = tls.expires
        if tls.error:
            items.append(
                _item(
                    "ssl",
                    "Domain and certificate",
                    "Security certificate (SSL)",
                    "bad",
                    tls.error,
                    "Ask your web host to install a free certificate (Let’s Encrypt) and "
                    "renew it automatically.",
                    "high",
                )
            )
        else:
            items.append(
                _expiry_item(
                    "ssl",
                    "Security certificate (SSL)",
                    tls.expires,
                    "Renew the certificate (most hosts can do this automatically).",
                    f" — from {tls.issuer}" if tls.issuer else "",
                )
            )
        items += _website_items(domain)

    items += [
        _item(
            "email_" + i["key"],
            "Email",
            i["label"],
            "good" if i["ok"] else ("unknown" if i["ok"] is None else "bad"),
            i["found"],
            i["fix"],
            "medium" if i["key"] in ("spf", "dmarc") else "low",
        )
        for i in dnscheck.check(domain)["items"]
    ]
    items = [i for i in items if i]
    return Result(items, score(items), reg.expires, ssl_expires)


def _website_items(domain: str) -> list[dict]:
    out: list[dict] = []
    home = _get(f"https://{domain}/")
    plain = _get(f"http://{domain}/", limit=1)

    # http -> https
    loc = plain.headers.get("location", "") if plain else ""
    if plain is None:
        out.append(
            _item(
                "https_redirect",
                "Website security",
                "Sends visitors to https",
                "unknown",
                "Plain http:// did not answer.",
                "",
                "low",
            )
        )
    elif plain.status in (301, 302, 307, 308) and loc.startswith("https://"):
        out.append(
            _item(
                "https_redirect",
                "Website security",
                "Sends visitors to https",
                "good",
                f"http:// redirects to {loc[:80]}",
            )
        )
    else:
        out.append(
            _item(
                "https_redirect",
                "Website security",
                "Sends visitors to https",
                "bad",
                "Visitors who type http:// stay on the unsafe version.",
                "Turn on “Force HTTPS” (or redirect http to https) at your host.",
                "medium",
            )
        )

    if home is None:
        out.append(
            _item(
                "reachable",
                "Website security",
                "Website online",
                "bad",
                "The https home page did not answer.",
                "Check your hosting.",
                "high",
            )
        )
        return out

    h = home.headers
    hsts = h.get("strict-transport-security", "")
    out.append(
        _item(
            "hsts",
            "Website security",
            "Always use https (HSTS)",
            "good" if "max-age" in hsts else "warn",
            hsts or "Not set",
            ""
            if hsts
            else "Add Strict-Transport-Security: max-age=31536000 once https works "
            "everywhere on your site.",
            "low",
        )
    )
    csp = h.get("content-security-policy", "")
    framing = h.get("x-frame-options", "") or ("frame-ancestors" in csp and "CSP frame-ancestors")
    out.append(
        _item(
            "clickjacking",
            "Website security",
            "Protection from fake overlays (clickjacking)",
            "good" if framing else "warn",
            framing or "Not set",
            "" if framing else "Add X-Frame-Options: SAMEORIGIN (or CSP frame-ancestors).",
            "medium",
        )
    )
    out.append(
        _item(
            "csp",
            "Website security",
            "Content Security Policy",
            "good" if csp else "warn",
            (csp[:120] + "…") if len(csp) > 120 else (csp or "Not set"),
            ""
            if csp
            else "A Content-Security-Policy limits which scripts can run, which "
            "blocks most injected code. Ask your developer to add one.",
            "low",
        )
    )
    for name, label, fix, sev in SECURITY_HEADERS:
        v = h.get(name, "")
        out.append(
            _item(
                name,
                "Website security",
                label,
                "good" if v else "warn",
                v or "Not set",
                "" if v else fix,
                sev,
            )
        )

    # Software versions shown to everyone
    shown = []
    for name in ("server", "x-powered-by", "x-aspnet-version"):
        v = h.get(name, "")
        if v and VERSION_RE.search(v):
            shown.append(f"{name}: {v}")
    gen = GENERATOR_RE.search(home.body)
    if gen and VERSION_RE.search(gen.group(1).decode("utf-8", "replace")):
        shown.append("page says: " + gen.group(1).decode("utf-8", "replace"))
    out.append(
        _item(
            "versions",
            "Software",
            "Software versions hidden",
            "warn" if shown else "good",
            "; ".join(shown) or "No version numbers shown",
            "Hide version numbers (attackers look for old versions). Ask your host to switch "
            "off server tokens / X-Powered-By, and keep your CMS and plugins updated."
            if shown
            else "",
            "low",
        )
    )

    # Cookies
    weak = []
    for ck in home.cookies:
        name = ck.split("=", 1)[0].strip()
        low = ck.lower()
        missing = [
            f
            for f, tag in (("Secure", "secure"), ("HttpOnly", "httponly"), ("SameSite", "samesite"))
            if tag not in low
        ]
        if missing:
            weak.append(f"{name} (no {', '.join(missing)})")
    if home.cookies:
        out.append(
            _item(
                "cookies",
                "Website security",
                "Cookies set safely",
                "warn" if weak else "good",
                "; ".join(weak[:5]) or f"{len(home.cookies)} cookie(s), all protected",
                "Mark cookies Secure, HttpOnly and SameSite (your developer or plugin settings)."
                if weak
                else "",
                "low",
            )
        )

    mixed = MIXED_RE.findall(home.body)
    out.append(
        _item(
            "mixed_content",
            "Website security",
            "No unsafe (http) content on https pages",
            "warn" if mixed else "good",
            f"{len(mixed)} item(s) load over http, e.g. {mixed[0][:90].decode('utf-8', 'replace')}"
            if mixed
            else "All content loads over https",
            "Change those addresses to https:// so browsers do not block them." if mixed else "",
            "low",
        )
    )

    # Files that must never be public
    found = []
    for path, what, proof in EXPOSED:
        page = _get(f"https://{domain}{path}", limit=PROBE_BYTES)
        if page is not None and page.status == 200 and proof.search(page.body):
            found.append(f"{what}: https://{domain}{path}")
    out.append(
        _item(
            "exposed_files",
            "Exposed files",
            "Private files not public",
            "bad" if found else "good",
            "; ".join(found) or f"Checked {len(EXPOSED)} common private files: none public",
            "Remove these files from the website (or block them at your host) right away, then "
            "change any passwords or keys they contain."
            if found
            else "",
            "high",
        )
    )
    return out


PENALTY = {
    ("bad", "high"): 25,
    ("bad", "medium"): 12,
    ("bad", "low"): 6,
    ("warn", "high"): 10,
    ("warn", "medium"): 6,
    ("warn", "low"): 3,
}


def score(items: list[dict]) -> int:
    return max(0, 100 - sum(PENALTY.get((i["status"], i["severity"]), 0) for i in items))
