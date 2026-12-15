"""Sending SMS through the business's own account: Twilio, or any HTTP SMS API.

Many Nigerian SMS companies have a simple web API; the "HTTP" option fits most of them:
the business tells us the address, whether it takes JSON or a form, where the key goes
(a header or a body field), the field names, and any fixed extra fields it needs.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

import httpx

from app.modules.integrations.publishers import check_public_https_url
from app.modules.messaging import senders
from app.modules.messaging.senders import SendError

TWILIO_API = "https://api.twilio.com/2010-04-01"
TWILIO_SID_RE = re.compile(r"^AC[0-9a-fA-F]{32}$")
TWILIO_SERVICE_RE = re.compile(r"^MG[0-9a-fA-F]{32}$")
SENDER_ID_RE = re.compile(r"^(?=.*[A-Za-z])[A-Za-z0-9 ]{1,11}$")  # alphanumeric sender name
E164_RE = re.compile(r"^\+[1-9][0-9]{7,14}$")

# --- How long is an SMS? -----------------------------------------------------------------------

# The GSM 03.38 alphabet: one "character" each. The extension set costs two.
GSM7_BASIC = set(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
)
GSM7_EXTENDED = set("^{}\\[~]|€\f")


@dataclass
class Segments:
    encoding: str  # "GSM-7" (plain letters) or "Unicode" (emoji, ₦, some accents)
    characters: int  # counted the way phone networks count them
    segments: int  # how many SMS this costs per person
    per_segment: int
    unicode_characters: list[str]  # which characters forced Unicode (to help shorten it)


def segments(text: str) -> Segments:
    if all(c in GSM7_BASIC or c in GSM7_EXTENDED for c in text):
        n = sum(2 if c in GSM7_EXTENDED else 1 for c in text)
        single, multi = 160, 153
        enc, odd = "GSM-7", []
    else:
        n = len(text.encode("utf-16-le")) // 2  # emoji count as two
        single, multi = 70, 67
        enc = "Unicode"
        odd = sorted({c for c in text if c not in GSM7_BASIC and c not in GSM7_EXTENDED})[:10]
    if n == 0:
        count = 0
    elif n <= single:
        count = 1
    else:
        count = -(-n // multi)
    return Segments(enc, n, count, single if count <= 1 else multi, odd)


# --- Numbers -----------------------------------------------------------------------------------


def phone_for_api(e164: str, style: str) -> str:
    """'+2348031234567' -> as the provider wants it: with '+', or digits only."""
    return e164 if style == "plus" else e164.lstrip("+")


# --- Twilio ------------------------------------------------------------------------------------


def _twilio_auth(config: dict, token: str) -> tuple[str, str]:
    return (config["account_sid"], token)


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=senders.TIMEOUT, transport=senders._transport, follow_redirects=False
    )


def twilio_test(config: dict, token: str) -> str:
    try:
        with _client() as c:
            r = c.get(
                f"{TWILIO_API}/Accounts/{config['account_sid']}.json",
                auth=_twilio_auth(config, token),
            )
    except httpx.HTTPError:
        raise SendError("Could not reach Twilio", retryable=True) from None
    if r.status_code in (401, 403, 404):
        raise SendError(
            "Twilio refused the Account SID or Auth Token. Copy both again from your "
            "Twilio console.",
            retryable=False,
        )
    if r.status_code >= 300:
        raise senders._http_error(r, "Twilio")
    status = (r.json().get("status") or "").lower()
    if status and status != "active":
        raise SendError(f"Your Twilio account is {status}. It must be active.", retryable=False)
    return "Connected to your Twilio account."


def twilio_send(
    config: dict, token: str, to: str, text: str, status_callback: str | None = None
) -> str:
    data = {"To": to, "Body": text}
    if status_callback:
        data["StatusCallback"] = status_callback
    sender = config["sender"]
    if TWILIO_SERVICE_RE.match(sender):
        data["MessagingServiceSid"] = sender
    else:
        data["From"] = sender
    try:
        with _client() as c:
            r = c.post(
                f"{TWILIO_API}/Accounts/{config['account_sid']}/Messages.json",
                data=data,
                auth=_twilio_auth(config, token),
            )
    except httpx.HTTPError:
        raise SendError("Could not reach Twilio", retryable=True) from None
    if r.status_code >= 300:
        raise _twilio_error(r)
    return str(r.json().get("sid") or "")


def _twilio_error(r: httpx.Response) -> SendError:
    try:
        body = r.json()
    except ValueError:
        body = {}
    code = body.get("code")
    # A few common Twilio error codes, in plain words.
    known = {
        21211: "This phone number is not valid.",
        21408: "Your Twilio account is not allowed to send to this country. Turn it on "
        "in Twilio's Geo Permissions.",
        21610: "This person replied STOP to your number, so Twilio blocks messages to them.",
        21612: "Twilio cannot send from this sender to this number.",
        21614: "This number cannot receive SMS.",
        21606: "This sender number cannot send SMS. Use an SMS-capable number or sender ID.",
        20003: "Twilio refused the Account SID or Auth Token.",
    }
    if code in known:
        return SendError(
            known[code],
            retryable=False,
            bad_recipient=code in (21211, 21614),
            opted_out=code == 21610,
        )
    return senders._http_error(r, "Twilio")


# --- Any HTTP SMS API --------------------------------------------------------------------------

HTTP_SMS_FIELDS = {"to_field": "to", "message_field": "message", "sender_field": "from"}


def http_sms_send(config: dict, secret: str | None, to: str, text: str) -> str:
    try:
        url = check_public_https_url(config["url"])
    except ValueError as exc:
        raise SendError(str(exc), retryable=False) from None
    f = {k: config.get(k) or v for k, v in HTTP_SMS_FIELDS.items()}
    body: dict = dict(config.get("extra_fields") or {})
    body[f["to_field"]] = phone_for_api(to, config.get("phone_style", "plus"))
    body[f["message_field"]] = text
    if config.get("sender"):
        body[f["sender_field"]] = config["sender"]
    headers = {"User-Agent": "WorkfluxMarketingHQ/1.0"}
    if secret:
        if config.get("key_in") == "body":
            body[config.get("key_field") or "api_key"] = secret
        else:
            headers[config.get("auth_header") or "Authorization"] = secret
    try:
        with _client() as c:
            if config.get("body_format") == "form":
                r = c.post(url, data={k: str(v) for k, v in body.items()}, headers=headers)
            else:
                headers["Content-Type"] = "application/json"
                r = c.post(url, content=json.dumps(body).encode(), headers=headers)
    except httpx.HTTPError:
        raise SendError("Could not reach the SMS service", retryable=True) from None
    if r.status_code >= 300:
        raise senders._http_error(r, "The SMS service")
    try:
        data = r.json()
    except ValueError:
        return f"http-{r.status_code}"
    if isinstance(data, dict):
        for k in ("message_id", "id", "messageId", "sid", "reference"):
            if data.get(k):
                return str(data[k])
    return f"http-{r.status_code}"


# --- One entry point ---------------------------------------------------------------------------


def send_sms(
    provider: str,
    config: dict,
    secret: str | None,
    to: str,
    text: str,
    status_callback: str | None = None,
) -> str:
    if not E164_RE.match(to):
        raise SendError("This phone number is not valid", retryable=False, bad_recipient=True)
    if provider == "twilio":
        return twilio_send(config, secret or "", to, text, status_callback)
    if provider == "http_sms":
        return http_sms_send(config, secret, to, text)
    raise SendError("This account cannot send SMS", retryable=False)


def test_connection(provider: str, config: dict, secret: str | None) -> str:
    if provider == "twilio":
        return twilio_test(config, secret or "")
    if provider == "http_sms":
        try:
            check_public_https_url(config["url"])
        except ValueError as exc:
            raise SendError(str(exc), retryable=False) from None
        return "The address looks right. Send a test SMS to be sure it works."
    raise SendError("Unknown account type", retryable=False)
