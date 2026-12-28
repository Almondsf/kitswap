import re

import pytest

from app.domain.credentials import (
    RECOVERY_ALPHABET,
    keyed_hash,
    new_recovery_code,
    new_token,
    normalize_recovery_code,
)
from app.domain.errors import InvalidRecoveryCode

KEY = b"k" * 32


def test_tokens_are_random_and_url_safe() -> None:
    tokens = {new_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{22}", token) for token in tokens)


def test_recovery_code_format() -> None:
    code = new_recovery_code()
    assert re.fullmatch(r"KS-[A-Z2-9]{4}-[A-Z2-9]{4}", code)
    assert all(char in RECOVERY_ALPHABET for char in code[3:].replace("-", ""))


def test_recovery_alphabet_avoids_lookalikes() -> None:
    for confusable in "01OI":
        assert confusable not in RECOVERY_ALPHABET


@pytest.mark.parametrize(
    "typed",
    ["KS-7Q4M-2XRT", "ks-7q4m-2xrt", " KS 7Q4M 2XRT ", "7Q4M2XRT", "7q4m-2xrt"],
)
def test_recovery_code_input_is_forgiving(typed: str) -> None:
    assert normalize_recovery_code(typed) == "7Q4M2XRT"


@pytest.mark.parametrize("typed", ["", "KS-7Q4M", "KS-7Q4M-2XRT-9", "KS-0O1I-2XRT", "KS-7Q4M-2XR!"])
def test_malformed_recovery_codes_are_rejected(typed: str) -> None:
    with pytest.raises(InvalidRecoveryCode):
        normalize_recovery_code(typed)


def test_generated_codes_round_trip_through_normalisation() -> None:
    code = new_recovery_code()
    assert normalize_recovery_code(code) == code[3:].replace("-", "")


def test_keyed_hash_is_deterministic_and_keyed() -> None:
    assert keyed_hash(KEY, "abc") == keyed_hash(KEY, "abc")
    assert keyed_hash(KEY, "abc") != keyed_hash(KEY, "abd")
    assert keyed_hash(KEY, "abc") != keyed_hash(b"x" * 32, "abc")
    assert re.fullmatch(r"[0-9a-f]{64}", keyed_hash(KEY, "abc"))
