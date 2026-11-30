import pytest
from pydantic import ValidationError

from app.config import Settings

VALID_KEY = "k" * 32
DB_URL = "postgresql+psycopg://u:p@localhost:5432/kitswap"


def make_settings(**overrides: str | None) -> Settings:
    values: dict[str, str | None] = {"database_url": DB_URL, "secret_key": VALID_KEY}
    values.update(overrides)
    return Settings(_env_file=None, **values)  # pyright: ignore[reportCallIssue, reportArgumentType]


def test_dev_defaults_are_accepted() -> None:
    settings = make_settings()
    assert settings.env == "dev"
    assert settings.rate_limit_storage_uri == "memory://"


def test_short_secret_key_is_rejected() -> None:
    with pytest.raises(ValidationError, match="secret_key"):
        make_settings(secret_key="change-me")


def test_secret_key_is_hidden_in_repr() -> None:
    assert VALID_KEY not in repr(make_settings())


def test_prod_rejects_in_memory_rate_limits() -> None:
    with pytest.raises(ValidationError, match="shared rate-limit storage"):
        make_settings(env="prod")


def test_prod_rejects_a_test_database_url() -> None:
    with pytest.raises(ValidationError, match="TEST_DATABASE_URL"):
        make_settings(
            env="prod",
            rate_limit_storage_uri="redis://cache:6379/0",
            test_database_url="postgresql+psycopg://u:p@localhost/kitswap_test",
        )


def test_prod_with_shared_storage_is_accepted() -> None:
    settings = make_settings(env="prod", rate_limit_storage_uri="redis://cache:6379/0")
    assert settings.env == "prod"
