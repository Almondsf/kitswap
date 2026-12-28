"""Identity tokens and recovery codes. Pure: randomness and hashing only, no I/O.

Both values are random and high-entropy, so a keyed HMAC-SHA256 is enough to store
them: a leaked database alone yields nothing usable (the key lives in config), and
lookups stay a single indexed equality. A slow password hash is unnecessary because
nothing here is human-chosen.
"""

import hashlib
import hmac
import secrets

from app.domain.errors import InvalidRecoveryCode

TOKEN_BYTES = 16
# No 0/O/1/I: codes get copied by hand from screenshots and chats.
RECOVERY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
RECOVERY_CODE_LENGTH = 8
RECOVERY_PREFIX = "KS"


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def new_recovery_code() -> str:
    """A fresh code like KS-7Q4M-2XRT (40 bits of randomness)."""
    chars = "".join(secrets.choice(RECOVERY_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
    return f"{RECOVERY_PREFIX}-{chars[:4]}-{chars[4:]}"


def normalize_recovery_code(typed: str) -> str:
    """Canonical 8-character form; ignores case, spaces, dashes and the KS prefix."""
    compact = typed.upper().replace("-", "").replace(" ", "")
    if compact.startswith(RECOVERY_PREFIX) and len(compact) == RECOVERY_CODE_LENGTH + 2:
        compact = compact[len(RECOVERY_PREFIX) :]
    if len(compact) != RECOVERY_CODE_LENGTH:
        raise InvalidRecoveryCode()
    if any(char not in RECOVERY_ALPHABET for char in compact):
        raise InvalidRecoveryCode()
    return compact


def keyed_hash(key: bytes, value: str) -> str:
    """Hex HMAC-SHA256 of value under key. Used for tokens and recovery codes."""
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()
