import re

from app.domain.credentials import keyed_hash, new_token

KEY = b"k" * 32


def test_tokens_are_random_and_url_safe() -> None:
    tokens = {new_token() for _ in range(50)}
    assert len(tokens) == 50
    assert all(re.fullmatch(r"[A-Za-z0-9_-]{43}", token) for token in tokens)


def test_keyed_hash_is_deterministic_and_keyed() -> None:
    assert keyed_hash(KEY, "abc") == keyed_hash(KEY, "abc")
    assert keyed_hash(KEY, "abc") != keyed_hash(KEY, "abd")
    assert keyed_hash(KEY, "abc") != keyed_hash(b"x" * 32, "abc")
    assert re.fullmatch(r"[0-9a-f]{64}", keyed_hash(KEY, "abc"))
