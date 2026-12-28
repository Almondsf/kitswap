"""Password policy and Argon2id hashing. Pure computation, no I/O.

Policy follows NIST SP 800-63B: length matters, composition rules don't. 8+
characters, any characters allowed, upper bound only to cap hashing cost.
"""

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.domain.errors import WeakPassword

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()  # argon2id with the library's current recommended parameters

# Verified against when an email has no account, so a failed login takes the same
# time whether or not the email exists (no account enumeration by timing).
DUMMY_HASH = _hasher.hash("kitswap-dummy-password")


def validate_password(password: str) -> None:
    if not password.strip():
        raise WeakPassword()
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise WeakPassword()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False
