import logging

import pytest

from app.logging_setup import RedactingFilter
from app.web import is_trusted_origin


@pytest.mark.parametrize(
    ("origin", "referer", "host", "trusted"),
    [
        ("https://kitswap.ng", None, "kitswap.ng", True),
        (None, "https://kitswap.ng/join", "kitswap.ng", True),
        ("http://localhost:8000", None, "localhost:8000", True),
        ("https://evil.example", None, "kitswap.ng", False),
        (None, "https://evil.example/page", "kitswap.ng", False),
        # Browsers send Origin: null for opaque/no-referrer contexts: never trust it.
        ("null", None, "kitswap.ng", False),
        # Lookalike host must not pass a prefix/suffix check.
        ("https://kitswap.ng.evil.example", None, "kitswap.ng", False),
        # Old browsers that send neither header are allowed (SameSite=Lax still applies).
        (None, None, "kitswap.ng", True),
    ],
)
def test_is_trusted_origin(
    origin: str | None, referer: str | None, host: str, trusted: bool
) -> None:
    assert is_trusted_origin(origin=origin, referer=referer, host=host) is trusted


def _redact(message: str, *args: object) -> str:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, message, args, None)
    assert RedactingFilter().filter(record) is True
    return record.getMessage()


def test_redacts_reset_tokens_like_uvicorn_access_logs() -> None:
    line = _redact(
        '%s - "%s %s HTTP/%s" %d', "1.2.3.4", "GET", "/reset-password?token=AbC_dEf-123", "1.1", 200
    )
    assert "AbC_dEf-123" not in line
    assert "/reset-password?token=<redacted>" in line


@pytest.mark.parametrize("phone", ["+2348031234567", "2348031234567", "08031234567"])
def test_redacts_phone_numbers(phone: str) -> None:
    line = _redact("lookup for %s failed", phone)
    assert phone not in line
    assert "<phone>" in line


@pytest.mark.parametrize("email", ["ada@example.com", "Ada.Lovelace+kit@mail.co.uk"])
def test_redacts_email_addresses(email: str) -> None:
    line = _redact("smtp refused %s", email)
    assert email not in line
    assert "<email>" in line


def test_leaves_ordinary_messages_alone() -> None:
    assert _redact("signup user_id=%s items=%s", 42, 3) == "signup user_id=42 items=3"
