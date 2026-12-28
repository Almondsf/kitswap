"""Keyed hashing of random tokens (login sessions, reset links)."""

from app.config import get_settings
from app.domain.credentials import keyed_hash


def hash_secret(value: str) -> str:
    """HMAC a token with the app's SECRET_KEY; only this hash is ever stored."""
    key = get_settings().secret_key.get_secret_value().encode("utf-8")
    return keyed_hash(key, value)
