"""Small Paystack API client. Card details never touch Marketing HQ: people pay on
Paystack's own page, and Paystack tells us the result."""

import hashlib
import hmac
import logging

import httpx

from app.core.config import get_settings
from app.modules.billing.service import BillingError

log = logging.getLogger(__name__)
BASE = "https://api.paystack.co"

# Tests replace this with an httpx.MockTransport, so no test ever reaches Paystack.
TRANSPORT: httpx.BaseTransport | None = None


class PaystackError(BillingError):
    status_code = 502


class NotConfigured(BillingError):
    status_code = 409


def configured() -> bool:
    return bool(get_settings().paystack_secret_key)


def _secret() -> str:
    secret = get_settings().paystack_secret_key
    if not secret:
        raise NotConfigured("Online payment is not set up yet. Please try again later.")
    return secret


def request(method: str, path: str, *, json: dict | None = None) -> dict:
    headers = {"Authorization": f"Bearer {_secret()}", "Content-Type": "application/json"}
    try:
        with httpx.Client(base_url=BASE, timeout=20.0, transport=TRANSPORT) as client:
            response = client.request(method, path, json=json, headers=headers)
    except httpx.HTTPError as exc:
        log.warning("Paystack %s %s could not be reached: %s", method, path, type(exc).__name__)
        raise PaystackError("Could not reach Paystack. Please try again.") from exc
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code >= 400 or not body.get("status"):
        log.error(
            "Paystack refused %s %s (HTTP %s): %s",
            method,
            path,
            response.status_code,
            body.get("message"),
        )
        raise PaystackError(body.get("message") or "Paystack could not complete the request.")
    return body.get("data") or {}


def create_plan(name: str, interval: str, amount: int, currency: str) -> str:
    data = request(
        "POST",
        "/plan",
        json={"name": name, "interval": interval, "amount": amount, "currency": currency},
    )
    return data["plan_code"]


def initialize(
    *,
    email: str,
    amount: int,
    currency: str,
    plan_code: str,
    reference: str,
    callback_url: str,
    metadata: dict,
) -> dict:
    return request(
        "POST",
        "/transaction/initialize",
        json={
            "email": email,
            "amount": amount,
            "currency": currency,
            "plan": plan_code,
            "reference": reference,
            "callback_url": callback_url,
            "metadata": metadata,
        },
    )


def verify(reference: str) -> dict:
    return request("GET", f"/transaction/verify/{reference}")


def fetch_customer(code: str) -> dict:
    return request("GET", f"/customer/{code}")


def list_subscriptions(customer_id: int) -> list[dict]:
    data = request("GET", f"/subscription?customer={int(customer_id)}&perPage=50")
    return data if isinstance(data, list) else []


def disable_subscription(code: str, token: str) -> None:
    request("POST", "/subscription/disable", json={"code": code, "token": token})


def manage_link(code: str) -> str:
    return request("GET", f"/subscription/{code}/manage/link").get("link", "")


def signature_ok(raw_body: bytes, signature: str | None) -> bool:
    """Paystack signs every webhook with HMAC-SHA512 of the raw body, keyed by the secret."""
    secret = get_settings().paystack_secret_key
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature.strip().lower())
