import pytest

from app.domain.email import normalize_email
from app.domain.errors import InvalidEmail, WeakPassword
from app.domain.passwords import (
    MAX_PASSWORD_LENGTH,
    MIN_PASSWORD_LENGTH,
    hash_password,
    validate_password,
    verify_password,
)

# --- passwords ---


def test_hash_is_not_the_password_and_verifies() -> None:
    hashed = hash_password("correct horse battery")
    assert "correct horse battery" not in hashed
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "correct horse battery") is True


def test_wrong_password_does_not_verify() -> None:
    assert verify_password(hash_password("correct horse battery"), "wrong horse") is False


def test_same_password_hashes_differently_each_time() -> None:
    assert hash_password("same password") != hash_password("same password")


def test_garbage_hash_never_verifies() -> None:
    assert verify_password("not-a-hash", "anything") is False


@pytest.mark.parametrize(
    "password",
    ["", "short", "a" * (MIN_PASSWORD_LENGTH - 1), " " * 12, "a" * (MAX_PASSWORD_LENGTH + 1)],
)
def test_weak_passwords_are_rejected(password: str) -> None:
    with pytest.raises(WeakPassword) as caught:
        validate_password(password)
    assert caught.value.field == "password"


@pytest.mark.parametrize("password", ["a" * MIN_PASSWORD_LENGTH, "my camp kit 2026", "Pässwörd🙂x"])
def test_reasonable_passwords_are_accepted(password: str) -> None:
    validate_password(password)


# --- email ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Ada@Example.com", "ada@example.com"),
        ("  ada@example.com ", "ada@example.com"),
        ("ADA.LOVELACE+kit@gmail.com", "ada.lovelace+kit@gmail.com"),
    ],
)
def test_emails_are_normalised(raw: str, expected: str) -> None:
    assert normalize_email(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "ada", "ada@", "@example.com", "ada@@example.com"])
def test_invalid_emails_are_rejected(raw: str) -> None:
    with pytest.raises(InvalidEmail) as caught:
        normalize_email(raw)
    assert caught.value.field == "email"
    assert raw.strip() == "" or raw not in caught.value.message
