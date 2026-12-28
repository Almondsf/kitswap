"""Random tokens (login sessions, password-reset links) and their keyed hash.

Tokens are random and high-entropy, so a keyed HMAC-SHA256 is enough to store them:
a leaked database alone yields no usable token (the key lives in config), and lookups
stay a single indexed equality. Passwords are different (human-chosen) and use
Argon2; see app/domain/passwords.py.
"""

import hashlib
import hmac
import secrets

TOKEN_BYTES = 32


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def keyed_hash(key: bytes, value: str) -> str:
    """Hex HMAC-SHA256 of value under key."""
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()
