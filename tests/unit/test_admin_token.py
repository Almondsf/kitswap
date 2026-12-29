from datetime import UTC, datetime, timedelta

from app.domain.admin_token import ADMIN_SESSION_LIFETIME, admin_token_is_valid, make_admin_token

KEY = b"k" * 32
NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)


def test_fresh_token_is_valid() -> None:
    assert admin_token_is_valid(KEY, make_admin_token(KEY, NOW), NOW) is True


def test_token_expires() -> None:
    token = make_admin_token(KEY, NOW)
    assert (
        admin_token_is_valid(KEY, token, NOW + ADMIN_SESSION_LIFETIME + timedelta(seconds=1))
        is False
    )


def test_token_from_another_key_is_rejected() -> None:
    # Changing ADMIN_PASSWORD changes the key, which logs every admin out.
    assert admin_token_is_valid(b"x" * 32, make_admin_token(KEY, NOW), NOW) is False


def test_tampered_or_garbage_tokens_are_rejected() -> None:
    token = make_admin_token(KEY, NOW)
    expiry, signature = token.split(".")
    later = str(int(expiry) + 999999)
    assert admin_token_is_valid(KEY, f"{later}.{signature}", NOW) is False
    for garbage in ("", "abc", "1.2.3", ".", "notanumber.sig"):
        assert admin_token_is_valid(KEY, garbage, NOW) is False
