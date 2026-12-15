"""Auto-fill ("merge tags") and turning a written message into a safe email.

Write {{first_name}} and it becomes each person's first name. Add a fallback for people
without one: {{first_name|there}} -> "Hi there". Only the tags below exist; anything else
is reported as a mistake before sending, so nobody ever receives "Hi {{frist_name}}".

Emails are written as plain text. We turn that into simple HTML ourselves (escaped,
paragraphs, https links), so no one can put scripts or tricks into a campaign.
"""

from __future__ import annotations

import html
import re

TAGS = {
    "first_name": "First name",
    "last_name": "Last name",
    "name": "Full name",
    "company": "Company",
    "email": "Email",
    "phone": "Phone",
    "business_name": "Your business name",
}
TAG_RE = re.compile(r"\{\{\s*([A-Za-z_]+)\s*(?:\|\s*([^{}|]{0,40}?)\s*)?\}\}")
URL_RE = re.compile(r"https?://[^\s<>\"']{3,300}")


def problems(text: str) -> list[str]:
    """Plain-language list of auto-fill mistakes in a text."""
    out: list[str] = []
    for m in TAG_RE.finditer(text):
        if m.group(1).lower() not in TAGS:
            out.append(f"“{m.group(0)}” is not a known field. Use one of: {', '.join(TAGS)}.")
    leftover = TAG_RE.sub("", text)
    if "{{" in leftover or "}}" in leftover:
        out.append("There is a “{{” or “}}” that is not a complete field like {{first_name}}.")
    return list(dict.fromkeys(out))


def values_for(lead, business_name: str) -> dict[str, str]:
    name = (getattr(lead, "name", "") or "").strip()
    parts = name.split()
    return {
        "first_name": parts[0] if parts else "",
        "last_name": parts[-1] if len(parts) > 1 else "",
        "name": name,
        "company": getattr(lead, "company", "") or "",
        "email": getattr(lead, "email", "") or "",
        "phone": getattr(lead, "phone", "") or "",
        "business_name": business_name,
    }


def render(text: str, values: dict[str, str]) -> str:
    def sub(m: re.Match) -> str:
        key = m.group(1).lower()
        if key not in TAGS:
            return m.group(0)
        v = (values.get(key) or "").strip()
        return v or (m.group(2) or "").strip()

    out = TAG_RE.sub(sub, text)
    # A missing value with no fallback can leave "Hi ," or double spaces: tidy them.
    out = re.sub(r"[ \t]+([,.!?])", r"\1", out)
    return re.sub(r"[ \t]{2,}", " ", out)


def _linkify(escaped_line: str) -> str:
    def a(m: re.Match) -> str:
        url = m.group(0).rstrip(".,);")
        tail = m.group(0)[len(url) :]
        return f'<a href="{url}" style="color:#4f46e5">{url}</a>{tail}'

    return URL_RE.sub(a, escaped_line)


def email_html(body_text: str, footer_text: str) -> str:
    """Plain text -> simple, safe HTML (escaped, paragraphs, line breaks, https links)."""
    paras = [p for p in re.split(r"\n\s*\n", body_text.strip()) if p.strip()]
    body = "".join(
        '<p style="margin:0 0 16px">'
        + "<br>".join(_linkify(html.escape(line)) for line in p.strip().splitlines())
        + "</p>"
        for p in paras
    )
    foot = "<br>".join(_linkify(html.escape(line)) for line in footer_text.strip().splitlines())
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f8fafc">'
        '<div style="max-width:600px;margin:0 auto;background:#ffffff;padding:24px;'
        "border-radius:12px;font-family:Arial,Helvetica,sans-serif;font-size:15px;"
        'line-height:1.6;color:#0f172a">'
        f"{body}"
        '<hr style="border:none;border-top:1px solid #e2e8f0;margin:24px 0">'
        f'<p style="margin:0;font-size:12px;color:#64748b">{foot}</p>'
        "</div></body></html>"
    )


def email_footer(business_name: str, unsubscribe_url: str) -> str:
    return (
        f"You are getting this because you agreed to hear from {business_name}.\n"
        f"Unsubscribe: {unsubscribe_url}"
    )


SMS_OPT_OUT = "Reply STOP to opt out."
