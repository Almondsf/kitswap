"""Stateless admin session tokens: "<expiry unix seconds>.<HMAC-SHA256>". Pure, no I/O.

The key is derived from SECRET_KEY and ADMIN_PASSWORD (app.routes.admin), so changing
the admin password invalidates every admin session at once.
"""

import hashlib
import hmac
from datetime import datetime, timedelta

ADMIN_SESSION_LIFETIME = timedelta(hours=12)


def _sign(key: bytes, expiry: int) -> str:
    return hmac.new(key, f"admin:{expiry}".encode(), hashlib.sha256).hexdigest()


def make_admin_token(key: bytes, now: datetime) -> str:
    expiry = int((now + ADMIN_SESSION_LIFETIME).timestamp())
    return f"{expiry}.{_sign(key, expiry)}"


def admin_token_is_valid(key: bytes, token: str, now: datetime) -> bool:
    expiry_text, _, signature = token.partition(".")
    if not expiry_text.isdigit() or not signature or "." in signature:
        return False
    expiry = int(expiry_text)
    if not hmac.compare_digest(_sign(key, expiry), signature):
        return False
    return now.timestamp() < expiry
