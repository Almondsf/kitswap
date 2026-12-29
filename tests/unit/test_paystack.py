import hashlib
import hmac

from app.paystack import signature_is_valid

SECRET = "sk_test_abc"
BODY = b'{"event":"charge.success","data":{"reference":"ks_1"}}'


def sign(body: bytes, secret: str = SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha512).hexdigest()


def test_valid_signature_is_accepted() -> None:
    assert signature_is_valid(SECRET, BODY, sign(BODY)) is True


def test_tampered_body_or_wrong_key_is_rejected() -> None:
    assert signature_is_valid(SECRET, BODY + b" ", sign(BODY)) is False
    assert signature_is_valid(SECRET, BODY, sign(BODY, "sk_test_other")) is False


def test_missing_signature_is_rejected() -> None:
    assert signature_is_valid(SECRET, BODY, None) is False
    assert signature_is_valid(SECRET, BODY, "") is False
