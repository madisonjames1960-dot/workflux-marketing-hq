"""Sending through the business's own account: any SMTP server, the Resend API, or any HTTP API.

Safety:
- Server names are looked up once and the address is checked: private, local and
  cloud-metadata addresses are refused, and we connect to exactly the address we checked
  (so a DNS trick cannot point us at an internal server afterwards).
- SMTP only on the usual mail ports, and only over an encrypted connection (SSL or
  STARTTLS) with a valid certificate; passwords are never sent in the clear.
- HTTP APIs must be https on a public address; redirects are not followed.
- Passwords and keys are never logged or put in error messages.
"""

from __future__ import annotations

import ipaddress
import json
import smtplib
import socket
import ssl
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import httpx

from app.modules.integrations.publishers import check_public_https_url

SMTP_PORTS = (25, 465, 587, 2525)
TIMEOUT = 15.0
RESEND_API = "https://api.resend.com"

_resolver = socket.getaddrinfo  # tests replace DNS
_transport: httpx.BaseTransport | None = None  # tests replace the network
_smtp_factory = None  # tests replace the SMTP connection: callable(config, ip) -> smtp object


class SendError(RuntimeError):
    """A plain-language reason the message could not be sent."""

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        bad_recipient: bool = False,
        opted_out: bool = False,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        # The address itself is the problem (another account would not help).
        self.bad_recipient = bad_recipient or opted_out
        # The person told the provider to stop (e.g. replied STOP).
        self.opted_out = opted_out


@dataclass
class OutEmail:
    to: str
    subject: str
    text: str
    html: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


# --- Addresses ---------------------------------------------------------------------------------


def _public_ip(host: str, port: int) -> str:
    host = host.strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
        raise SendError("Local server addresses are not allowed", retryable=False)
    try:
        infos = _resolver(host, port, proto=socket.IPPROTO_TCP)
    except OSError:
        raise SendError(f"The server “{host}” could not be found", retryable=False) from None
    ips = []
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise SendError("Private or local network addresses are not allowed", retryable=False)
        ips.append(str(ip))
    if not ips:
        raise SendError(f"The server “{host}” could not be found", retryable=False)
    return ips[0]


# --- The message -------------------------------------------------------------------------------


def build_email(config: dict, out: OutEmail) -> EmailMessage:
    msg = EmailMessage()
    from_email = config["from_email"]
    msg["From"] = formataddr((config.get("from_name") or "", from_email))
    msg["To"] = out.to
    msg["Subject"] = out.subject
    if config.get("reply_to"):
        msg["Reply-To"] = config["reply_to"]
    msg["Message-ID"] = make_msgid(domain=from_email.rsplit("@", 1)[-1])
    for k, v in out.headers.items():
        msg[k] = v
    msg.set_content(out.text)
    if out.html:
        msg.add_alternative(out.html, subtype="html")
    return msg


# --- SMTP --------------------------------------------------------------------------------------


class _PinnedSMTP(smtplib.SMTP):
    """Connects to an address we already checked; certificates are checked for the name."""

    def __init__(self, ip: str, **kw) -> None:
        self._pinned_ip = ip
        super().__init__(**kw)

    def _get_socket(self, host, port, timeout):
        return socket.create_connection((self._pinned_ip, port), timeout)


class _PinnedSMTPSSL(smtplib.SMTP_SSL):
    def __init__(self, ip: str, **kw) -> None:
        self._pinned_ip = ip
        super().__init__(**kw)

    def _get_socket(self, host, port, timeout):
        sock = socket.create_connection((self._pinned_ip, port), timeout)
        return self.context.wrap_socket(sock, server_hostname=self._host)


def _smtp_connect(config: dict, ip: str):
    if _smtp_factory is not None:
        return _smtp_factory(config, ip)
    ctx = ssl.create_default_context()
    host, port = config["host"], int(config["port"])
    if config.get("security") == "ssl":
        s = _PinnedSMTPSSL(ip, timeout=TIMEOUT, context=ctx)
        s.connect(host, port)
        return s
    s = _PinnedSMTP(ip, timeout=TIMEOUT)
    s.connect(host, port)
    s.ehlo()
    if not s.has_extn("starttls"):
        s.close()
        raise SendError(
            "This server does not offer a secure connection on this port. "
            "Try port 465 with SSL, or ask your email provider for their secure settings.",
            retryable=False,
        )
    s.starttls(context=ctx)
    s.ehlo()
    return s


def _smtp_session(config: dict, password: str):
    port = int(config["port"])
    if port not in SMTP_PORTS:
        raise SendError("Use one of the usual mail ports: 465, 587, 2525 or 25", retryable=False)
    ip = _public_ip(config["host"], port)
    try:
        s = _smtp_connect(config, ip)
        s.login(config["username"], password)
        return s
    except SendError:
        raise
    except smtplib.SMTPAuthenticationError:
        raise SendError(
            "The email server refused the username or password. Check them, or create an "
            "“app password” if your provider asks for one (Gmail and Zoho do).",
            retryable=False,
        ) from None
    except ssl.SSLCertVerificationError:
        raise SendError(
            f"The server’s security certificate is not valid for “{config['host']}”. "
            "Use the exact server name your email provider gives you.",
            retryable=False,
        ) from None
    except TimeoutError:
        raise SendError("The email server took too long to answer", retryable=True) from None
    except (smtplib.SMTPException, ssl.SSLError, OSError):
        raise SendError(
            "Could not connect to the email server. Check the server name, port and "
            "security setting.",
            retryable=True,
        ) from None


def smtp_test(config: dict, password: str) -> None:
    s = _smtp_session(config, password)
    try:
        s.noop()
    finally:
        try:
            s.quit()
        except (smtplib.SMTPException, OSError):
            pass


def smtp_send(config: dict, password: str, msg: EmailMessage) -> str:
    s = _smtp_session(config, password)
    try:
        refused = s.send_message(msg)
    except smtplib.SMTPRecipientsRefused:
        raise SendError(
            "The email server refused this address", retryable=False, bad_recipient=True
        ) from None
    except smtplib.SMTPSenderRefused:
        raise SendError(
            "The email server refused the “from” address. It usually must be the same as "
            "the account you log in with, or a domain you verified with your provider.",
            retryable=False,
        ) from None
    except smtplib.SMTPDataError as exc:
        raise SendError(
            f"The email server refused the message ({exc.smtp_code})",
            retryable=exc.smtp_code >= 400 and exc.smtp_code < 500,
        ) from None
    except (smtplib.SMTPException, OSError):
        raise SendError("The connection to the email server was lost", retryable=True) from None
    finally:
        try:
            s.quit()
        except (smtplib.SMTPException, OSError):
            pass
    if refused:
        raise SendError(
            "The email server refused this address", retryable=False, bad_recipient=True
        )
    return str(msg["Message-ID"])


# --- HTTP APIs ---------------------------------------------------------------------------------


def _client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, transport=_transport, follow_redirects=False)


def _http_error(r: httpx.Response, who: str) -> SendError:
    if r.status_code in (401, 403):
        return SendError(f"{who} refused the key. Check that it is correct.", retryable=False)
    if r.status_code == 429:
        return SendError(f"{who} says you are sending too fast. It will retry.", retryable=True)
    if r.status_code >= 500:
        return SendError(f"{who} had a problem ({r.status_code}). It will retry.", retryable=True)
    if 300 <= r.status_code < 400:
        return SendError(f"{who} tried to redirect; redirects are not followed", retryable=False)
    detail = ""
    try:
        body = r.json()
        detail = str(body.get("message") or body.get("error") or "")[:150]
    except (ValueError, AttributeError):
        pass
    return SendError(
        f"{who} refused the message ({r.status_code}){': ' + detail if detail else ''}",
        retryable=False,
    )


def resend_domains(api_key: str) -> list[dict]:
    """The domains on this Resend account and whether each is verified."""
    try:
        with _client() as c:
            r = c.get(f"{RESEND_API}/domains", headers={"Authorization": f"Bearer {api_key}"})
    except httpx.HTTPError:
        raise SendError("Could not reach Resend", retryable=True) from None
    if r.status_code >= 300:
        raise _http_error(r, "Resend")
    data = r.json().get("data") or []
    return [{"name": d.get("name"), "status": d.get("status")} for d in data if d.get("name")]


def resend_send(config: dict, api_key: str, out: OutEmail) -> str:
    body = {
        "from": formataddr((config.get("from_name") or "", config["from_email"])),
        "to": [out.to],
        "subject": out.subject,
        "text": out.text,
    }
    if out.html:
        body["html"] = out.html
    if config.get("reply_to"):
        body["reply_to"] = config["reply_to"]
    if out.headers:
        body["headers"] = out.headers
    try:
        with _client() as c:
            r = c.post(
                f"{RESEND_API}/emails", json=body, headers={"Authorization": f"Bearer {api_key}"}
            )
    except httpx.HTTPError:
        raise SendError("Could not reach Resend", retryable=True) from None
    if r.status_code >= 300:
        raise _http_error(r, "Resend")
    return str(r.json().get("id") or "")


HTTP_FIELDS = {
    "to_field": "to",
    "subject_field": "subject",
    "text_field": "text",
    "html_field": "html",
    "from_field": "from",
}


def http_email_send(config: dict, secret: str | None, out: OutEmail) -> str:
    try:
        url = check_public_https_url(config["url"])
    except ValueError as exc:
        raise SendError(str(exc), retryable=False) from None
    f = {k: config.get(k) or v for k, v in HTTP_FIELDS.items()}
    body = {
        f["to_field"]: out.to,
        f["subject_field"]: out.subject,
        f["text_field"]: out.text,
        f["from_field"]: formataddr((config.get("from_name") or "", config["from_email"])),
    }
    if out.html:
        body[f["html_field"]] = out.html
    headers = {"Content-Type": "application/json", "User-Agent": "WorkfluxMarketingHQ/1.0"}
    if secret:
        headers[config.get("auth_header") or "Authorization"] = secret
    try:
        with _client() as c:
            r = c.post(url, content=json.dumps(body).encode(), headers=headers)
    except httpx.HTTPError:
        raise SendError("Could not reach the sending service", retryable=True) from None
    if r.status_code >= 300:
        raise _http_error(r, "The sending service")
    try:
        data = r.json()
        return str(data.get("id") or data.get("message_id") or f"http-{r.status_code}")
    except (ValueError, AttributeError):
        return f"http-{r.status_code}"


# --- One entry point ---------------------------------------------------------------------------


def send_email(provider: str, config: dict, secret: str | None, out: OutEmail) -> str:
    """Send one email through a business's account. Returns the provider's message id."""
    if provider == "smtp":
        return smtp_send(config, secret or "", build_email(config, out))
    if provider == "resend":
        return resend_send(config, secret or "", out)
    if provider == "http_email":
        return http_email_send(config, secret, out)
    raise SendError("This account cannot send email", retryable=False)


def test_connection(provider: str, config: dict, secret: str | None) -> str:
    """Check an account without sending anything. Returns a plain-language result."""
    if provider == "smtp":
        smtp_test(config, secret or "")
        return "Connected and logged in to the email server."
    if provider == "resend":
        domains = resend_domains(secret or "")
        want = config["from_email"].rsplit("@", 1)[-1].lower()
        match = next((d for d in domains if (d["name"] or "").lower() == want), None)
        if match is None:
            raise SendError(
                f"The key works, but “{want}” is not added in your Resend account. "
                "Add and verify it in Resend first.",
                retryable=False,
            )
        if match["status"] != "verified":
            raise SendError(
                f"The key works, but “{want}” is not verified in Resend yet "
                f"(status: {match['status']}). Finish the DNS steps in Resend.",
                retryable=False,
            )
        return f"Key works and “{want}” is verified in Resend."
    if provider == "http_email":
        try:
            check_public_https_url(config["url"])
        except ValueError as exc:
            raise SendError(str(exc), retryable=False) from None
        return "The address looks right. Send a test email to be sure it works."
    raise SendError("Unknown account type", retryable=False)
