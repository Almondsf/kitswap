"""Paystack: start a checkout, verify a transaction, check webhook signatures.

Services depend on the PaymentGateway protocol, so tests use a fake and no real money
or network is involved. KitSwap never sees card or bank details: users pay on
Paystack's own page (card, bank transfer, USSD) and come back to /me/pay/callback.
"""

import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol

import httpx

from app.config import get_settings

TIMEOUT_SECONDS = 20


class GatewayError(Exception):
    """Paystack could not be reached or refused the request. Message is safe to log."""


@dataclass(frozen=True)
class VerifiedTransaction:
    reference: str
    status: str  # Paystack: "success", "failed", "abandoned", "ongoing", ...
    amount_kobo: int
    currency: str


class PaymentGateway(Protocol):
    def initialize(self, *, email: str, amount_kobo: int, reference: str, callback_url: str) -> str:
        """Create a checkout; returns the URL to send the user to."""
        ...

    def verify(self, reference: str) -> VerifiedTransaction: ...


class PaystackGateway:
    def __init__(self, secret_key: str, api_base: str) -> None:
        self._headers = {"Authorization": f"Bearer {secret_key}"}
        self._api_base = api_base.rstrip("/")

    def initialize(self, *, email: str, amount_kobo: int, reference: str, callback_url: str) -> str:
        body = {
            "email": email,
            "amount": amount_kobo,
            "currency": "NGN",
            "reference": reference,
            "callback_url": callback_url,
        }
        data = self._request("POST", "/transaction/initialize", json=body)
        url = data.get("authorization_url")
        if not isinstance(url, str):
            raise GatewayError("initialize response had no authorization_url")
        return url

    def verify(self, reference: str) -> VerifiedTransaction:
        data = self._request("GET", f"/transaction/verify/{reference}")
        amount = data.get("amount")
        return VerifiedTransaction(
            reference=str(data.get("reference", "")),
            status=str(data.get("status", "")),
            amount_kobo=amount if isinstance(amount, int) else 0,
            currency=str(data.get("currency", "")),
        )

    def _request(
        self, method: str, path: str, json: dict[str, str | int] | None = None
    ) -> dict[str, object]:
        if self._headers["Authorization"] == "Bearer ":
            raise GatewayError("PAYSTACK_SECRET_KEY is not configured")
        try:
            response = httpx.request(
                method,
                self._api_base + path,
                headers=self._headers,
                json=json,
                timeout=TIMEOUT_SECONDS,
            )
        except httpx.HTTPError as error:
            raise GatewayError(f"Paystack unreachable: {type(error).__name__}") from error
        if response.status_code >= 400:
            raise GatewayError(f"Paystack {method} {path.split('/')[1]} -> {response.status_code}")
        payload = response.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            raise GatewayError("Paystack response had no data")
        return data


def signature_is_valid(secret_key: str, raw_body: bytes, signature: str | None) -> bool:
    """Paystack signs webhooks with HMAC-SHA512 of the raw body, keyed by the secret key."""
    if not signature:
        return False
    expected = hmac.new(secret_key.encode("utf-8"), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


def get_gateway() -> PaymentGateway:
    """FastAPI dependency. Without a key, calls fail with GatewayError (shown politely)."""
    settings = get_settings()
    key = settings.paystack_secret_key.get_secret_value() if settings.paystack_secret_key else ""
    return PaystackGateway(key, settings.paystack_api_base)
