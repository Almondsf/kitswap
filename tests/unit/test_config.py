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


PROD_OK: dict[str, str | None] = {
    "env": "prod",
    "rate_limit_storage_uri": "redis://cache:6379/0",
    "public_base_url": "https://kitswap.ng",
    "smtp_host": "smtp-relay.brevo.com",
    "smtp_user": "user@example.com",
    "smtp_password": "smtp-key",
    "email_from": "no-reply@kitswap.ng",
}


def prod(**overrides: str | None) -> Settings:
    return make_settings(**{**PROD_OK, **overrides})


def test_prod_rejects_in_memory_rate_limits() -> None:
    with pytest.raises(ValidationError, match="shared rate-limit storage"):
        prod(rate_limit_storage_uri="memory://")


def test_prod_requires_smtp() -> None:
    with pytest.raises(ValidationError, match="SMTP"):
        prod(smtp_password=None)


def test_prod_requires_https_base_url() -> None:
    with pytest.raises(ValidationError, match="https"):
        prod(public_base_url="http://kitswap.ng")


def test_prod_rejects_a_test_database_url() -> None:
    with pytest.raises(ValidationError, match="TEST_DATABASE_URL"):
        prod(test_database_url="postgresql+psycopg://u:p@localhost/kitswap_test")


def test_complete_prod_settings_are_accepted() -> None:
    settings = prod()
    assert settings.env == "prod"
    assert settings.smtp_configured is True
    assert "smtp-key" not in repr(settings)


# --- staging (single-machine test deployments) ---


def test_staging_allows_in_memory_rate_limits_but_keeps_other_safeguards() -> None:
    staging = make_settings(**{**PROD_OK, "env": "staging", "rate_limit_storage_uri": "memory://"})
    assert staging.env == "staging"
    with pytest.raises(ValidationError, match="SMTP"):
        make_settings(**{**PROD_OK, "env": "staging", "smtp_password": None})
    with pytest.raises(ValidationError, match="https"):
        make_settings(**{**PROD_OK, "env": "staging", "public_base_url": "http://x.fly.dev"})


# --- database URLs as hosting providers give them ---


@pytest.mark.parametrize(
    ("given", "expected_prefix"),
    [
        (
            "postgresql://u:p@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require",
            "postgresql+psycopg://u:p@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require",
        ),
        ("postgres://u:p@host/db", "postgresql+psycopg://u:p@host/db"),
        (DB_URL, DB_URL),
    ],
)
def test_database_urls_are_normalised_to_psycopg(given: str, expected_prefix: str) -> None:
    assert make_settings(database_url=given).database_url == expected_prefix


# --- Neon pooled vs direct connections ---

POOLED = "postgresql://u:p@ep-x-pooler.eu-central-1.aws.neon.tech/db?sslmode=require"
DIRECT = "postgresql://u:p@ep-x.eu-central-1.aws.neon.tech/db?sslmode=require"


def test_migrations_use_the_direct_url_when_given() -> None:
    settings = make_settings(database_url=POOLED, database_url_unpooled=DIRECT)
    assert settings.migration_database_url.startswith("postgresql+psycopg://u:p@ep-x.eu")
    assert "-pooler" in settings.database_url


def test_migrations_fall_back_to_the_app_url() -> None:
    settings = make_settings()
    assert settings.migration_database_url == settings.database_url


def test_pooled_urls_are_detected() -> None:
    assert make_settings(database_url=POOLED).database_is_pooled is True
    assert make_settings(database_url=DIRECT).database_is_pooled is False
