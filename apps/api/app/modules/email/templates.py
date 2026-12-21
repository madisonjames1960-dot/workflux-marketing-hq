"""Email templates. Plain words, one clear button, a text version for every email.

Every value that comes from a user (names, organisation names) is HTML-escaped, so nobody
can put links or markup into someone else's email.
"""

from __future__ import annotations

from html import escape

from app.modules.email.service import EmailMessage

BRAND = "Workflux Marketing HQ"


def _layout(title: str, paragraphs: list[str], button: tuple[str, str] | None, footer: str) -> str:
    body = "".join(
        f'<p style="margin:0 0 16px;font-size:15px;line-height:1.5;color:#0f172a">{p}</p>'
        for p in paragraphs
    )
    btn = ""
    if button:
        label, url = button
        btn = (
            f'<p style="margin:24px 0"><a href="{escape(url, quote=True)}" '
            'style="background:#4f46e5;color:#ffffff;text-decoration:none;padding:12px 20px;'
            f'border-radius:8px;font-weight:600;display:inline-block">{escape(label)}</a></p>'
            '<p style="margin:0 0 16px;font-size:13px;color:#475569">If the button does not work, '
            "copy this link into your browser:<br>"
            f'<span style="word-break:break-all">{escape(url)}</span></p>'
        )
    return (
        '<!doctype html><html><body style="margin:0;background:#f8fafc;font-family:Segoe UI,'
        'Roboto,Arial,sans-serif"><div style="max-width:560px;margin:0 auto;padding:32px 20px">'
        '<p style="margin:0 0 24px;font-weight:700;font-size:16px">Work<span style="color:#4f46e5">'
        f'flux</span> Marketing HQ</p><div style="background:#ffffff;border:1px solid #e2e8f0;'
        'border-radius:12px;padding:24px">'
        f'<h1 style="margin:0 0 16px;font-size:20px">{escape(title)}</h1>'
        f'{body}{btn}</div><p style="margin:16px 0 0;font-size:12px;color:#64748b">{footer}</p>'
        "</div></body></html>"
    )


def _text(title: str, lines: list[str], link: str | None) -> str:
    out = [title, ""] + lines
    if link:
        out += ["", link]
    out += ["", f"— {BRAND}"]
    return "\n".join(out)


def verify_email(to: str, name: str, link: str) -> EmailMessage:
    title = "Confirm your email address"
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            "Please confirm this is your email address. The link works for 24 hours.",
        ],
        ("Confirm email", link),
        "If you did not create a Workflux Marketing HQ account, you can ignore this email.",
    )
    text = _text(
        title, [f"Hi {name},", "Please confirm your email address (link works for 24 hours):"], link
    )
    return EmailMessage(
        to, f"{title} · {BRAND}", html, text, "verify_email", links={"verify": link}
    )


def reset_password(to: str, name: str, link: str) -> EmailMessage:
    title = "Reset your password"
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            "Someone asked to reset the password for this account. "
            "If it was you, use the button below. "
            "The link works once, for 1 hour.",
        ],
        ("Choose a new password", link),
        "If you did not ask for this, ignore this email. Your password stays the same.",
    )
    text = _text(
        title, [f"Hi {name},", "Reset your password with this link (works once, for 1 hour):"], link
    )
    return EmailMessage(
        to, f"{title} · {BRAND}", html, text, "reset_password", links={"reset": link}
    )


def invitation(to: str, inviter: str, org: str, role: str, link: str) -> EmailMessage:
    title = f"Join {org} on {BRAND}"
    html = _layout(
        f"You're invited to join {org}",
        [
            f"{escape(inviter)} invited you to join <strong>{escape(org)}</strong> as <strong>"
            f"{escape(role)}</strong>.",
            "The invitation works for 7 days, only for this email address.",
        ],
        ("Accept invitation", link),
        "If you were not expecting this, you can ignore this email.",
    )
    text = _text(
        f"You're invited to join {org}",
        [f"{inviter} invited you to join {org} as {role}.", "Accept within 7 days:"],
        link,
    )
    return EmailMessage(to, title, html, text, "invitation", links={"invite": link})


_CODE_WHY = {
    "login": "to finish signing in",
    "setup": "to turn on two-step login",
    "disable": "to turn off two-step login",
}


def login_code(to: str, name: str, code: str, purpose: str) -> EmailMessage:
    title = f"Your code: {code}"
    why = _CODE_WHY.get(purpose, "to continue")
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            f"Use this code {why}:",
            f'<strong style="font-size:28px;letter-spacing:6px">{escape(code)}</strong>',
            "It works once and stops working in 10 minutes.",
        ],
        None,
        "Never share this code. We will never ask you for it. If you did not try to sign in, "
        "change your password straight away.",
    )
    text = _text(
        title,
        [
            f"Hi {name},",
            f"Use this code {why}: {code}",
            "It stops working in 10 minutes.",
            "Never share this code. If this was not you, change your password.",
        ],
        None,
    )
    return EmailMessage(to, f"{code} is your code · {BRAND}", html, text, "login_code")


def security_alert(to: str, name: str, what: str) -> EmailMessage:
    title = "Security change on your account"
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            f"This is to let you know: <strong>{escape(what)}</strong>.",
            "If this was you, there is nothing to do.",
        ],
        None,
        "If this was NOT you, reset your password straight away "
        "and contact your organisation's owner.",
    )
    text = _text(
        title,
        [
            f"Hi {name},",
            f"This is to let you know: {what}.",
            "If this was not you, reset your password straight away.",
        ],
        None,
    )
    return EmailMessage(to, f"{title} · {BRAND}", html, text, "security_alert")


def brand_threat_alert(
    to: str, name: str, workspace: str, items: list[tuple[str, str]], link: str
) -> EmailMessage:
    """items: (address, risk) pairs. Addresses are shown as plain text, never as links,
    so nobody is tempted to click a fake site from the email."""
    title = "Possible fake copies of your business found"
    rows = "<br>".join(
        f"{escape(risk.upper())} risk: {escape(addr.replace('.', '[.]'))}"
        for addr, risk in items[:10]
    )
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            f"Your Digital Supervisor found {len(items)} suspicious "
            f"address{'es' if len(items) != 1 else ''} for <strong>{escape(workspace)}</strong>:",
            rows,
            "Do not open these addresses. Review them in Brand Protection.",
        ],
        ("Open Brand Protection", link),
        "You get this email because you are an owner or admin of this workspace.",
    )
    text = _text(
        title,
        [f"Hi {name},", f"Suspicious addresses for {workspace}:"]
        + [f"{r.upper()}: {a.replace('.', '[.]')}" for a, r in items[:10]],
        link,
    )
    return EmailMessage(to, f"{title} · {BRAND}", html, text, "brand_threat_alert")


def expiry_reminder(
    to: str, name: str, workspace: str, what: str, domain: str, when: str, days: int, link: str
) -> EmailMessage:
    """what: "domain name" or "security certificate (SSL)"."""
    if days < 0:
        title = f"Your {what} for {domain} has expired"
        lead = (
            f"The {escape(what)} for <strong>{escape(domain)}</strong> expired on {escape(when)}."
        )
    else:
        title = f"Your {what} for {domain} expires in {days} day{'s' if days != 1 else ''}"
        lead = (
            f"The {escape(what)} for <strong>{escape(domain)}</strong> expires on "
            f"{escape(when)} ({days} day{'s' if days != 1 else ''} from now)."
        )
    tip = (
        "Renew it with your domain registrar and turn on auto-renew. If a domain expires, "
        "your website and email stop working, and someone else can buy the name."
        if what == "domain name"
        else "Ask your web host to renew it (most can renew it automatically). Without it, "
        "browsers warn visitors that your site is not safe."
    )
    html = _layout(
        title,
        [f"Hi {escape(name)},", lead, escape(tip), f"Business: {escape(workspace)}"],
        ("Open Website Health", link),
        "You get this email because you are an owner or admin of this workspace.",
    )
    text = _text(
        title, [f"Hi {name},", lead.replace("<strong>", "").replace("</strong>", ""), tip], link
    )
    return EmailMessage(to, f"{title} · {BRAND}", html, text, "expiry_reminder")


def website_health_report(
    to: str, name: str, workspace: str, rows: list[tuple[str, int, list[str]]], link: str
) -> EmailMessage:
    """rows: (domain, score out of 100, top problems in plain words)."""
    title = "Your monthly website health report"
    paras = [
        f"Hi {escape(name)},",
        f"Here is how the websites of <strong>{escape(workspace)}</strong> are doing:",
    ]
    lines = [f"Hi {name},", f"Website health for {workspace}:"]
    for domain, score, problems in rows:
        fix = "<br>".join("• " + escape(p) for p in problems[:5]) or "Nothing urgent to fix."
        paras.append(f"<strong>{escape(domain)}</strong>: {score}/100<br>{fix}")
        lines.append(f"{domain}: {score}/100")
        lines += [f"  - {p}" for p in problems[:5]] or ["  Nothing urgent to fix."]
    html = _layout(
        title,
        paras,
        ("See the full report", link),
        "You get this email because you are an owner or admin of this workspace.",
    )
    return EmailMessage(
        to, f"{title} · {BRAND}", html, _text(title, lines, link), "website_health_report"
    )


def _day(value) -> str:
    return value.strftime("%d %B %Y") if value else ""


def payment_receipt(
    to: str,
    *,
    org: str,
    plan: str,
    interval: str,
    amount: str,
    paid_on,
    access_until,
    reference: str,
    link: str,
) -> EmailMessage:
    title = "Payment received"
    lines = [
        f"Thank you. We received {amount} for {org}.",
        f"Plan: {plan} ({interval})",
        f"Paid on: {_day(paid_on)}",
        f"Access until: {_day(access_until)}",
        f"Reference: {reference}",
        "Your plan renews automatically. You can cancel any time on the Billing page.",
    ]
    html = _layout(
        title,
        [escape(line) for line in lines],
        ("Open Billing", link),
        "Keep this email as your receipt.",
    )
    return EmailMessage(
        to,
        f"{title}: {plan} plan · {BRAND}",
        html,
        _text(title, lines, link),
        "payment_receipt",
    )


def payment_failed(to: str, *, org: str, usable_until, link: str) -> EmailMessage:
    title = "We could not charge your card"
    lines = [
        f"The renewal payment for {org} on {BRAND} did not go through.",
        f"Your account stays fully usable until {_day(usable_until)}. "
        "After that it becomes view-only until a payment goes through.",
        "Open Billing and choose Update card, or pay again there.",
    ]
    html = _layout(
        title,
        [escape(line) for line in lines],
        ("Open Billing", link),
        "You are getting this because you pay for this account.",
    )
    return EmailMessage(to, f"{title} · {BRAND}", html, _text(title, lines, link), "payment_failed")


# --- Sign-up approval ----------------------------------------------------------------------


def signup_waiting(to: str, name: str, org: str) -> EmailMessage:
    title = "Your account is waiting for approval"
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            f"Thanks for signing up <strong>{escape(org)}</strong>. Your account is waiting for "
            "approval. We will email you as soon as it is approved.",
        ],
        None,
        "If you did not create a Workflux Marketing HQ account, you can ignore this email.",
    )
    text = _text(
        title,
        [
            f"Hi {name},",
            f"Thanks for signing up {org}. Your account is waiting for approval.",
            "We will email you as soon as it is approved.",
        ],
        None,
    )
    return EmailMessage(to, f"{title} · {BRAND}", html, text, "signup_waiting")


def signup_for_admin(to: str, name: str, email: str, org: str, link: str) -> EmailMessage:
    title = f"New sign-up waiting: {org}"
    html = _layout(
        title,
        [
            f"{escape(name)} ({escape(email)}) signed up with the organisation "
            f"<strong>{escape(org)}</strong>.",
            "They can't use Marketing HQ until you approve them.",
        ],
        ("Approve or decline", link),
        "You get this because you are a Marketing HQ platform admin.",
    )
    text = _text(
        title,
        [f"{name} ({email}) signed up with the organisation {org}.", "Approve or decline here:"],
        link,
    )
    return EmailMessage(
        to, f"{title} · {BRAND}", html, text, "signup_for_admin", links={"admin": link}
    )


def account_approved(to: str, name: str, org: str, link: str) -> EmailMessage:
    title = "Your account is approved"
    html = _layout(
        title,
        [
            f"Hi {escape(name)},",
            f"Good news: <strong>{escape(org)}</strong> has been approved, so you can now use "
            "Workflux Marketing HQ.",
        ],
        ("Open Marketing HQ", link),
        "You get this because you signed up for Workflux Marketing HQ.",
    )
    text = _text(
        title, [f"Hi {name},", f"{org} has been approved. You can now use Marketing HQ:"], link
    )
    return EmailMessage(
        to, f"{title} · {BRAND}", html, text, "account_approved", links={"open": link}
    )
