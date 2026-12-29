"""Application settings. The only module allowed to read environment variables.

Settings fail fast: a deploy with insecure configuration refuses to start rather
than running insecurely (see docs/engineering-practices.md).
"""

import os
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Tests point this at .env.test so a developer's local .env never changes test results.
ENV_FILE_VARIABLE = "KITSWAP_ENV_FILE"
DEFAULT_ENV_FILE = ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore")

    # App traffic. On Neon this is the pooled (PgBouncer, "-pooler") connection.
    database_url: str
    # Direct connection for migrations (Neon pulls it as DATABASE_URL_UNPOOLED).
    # Schema changes must not go through PgBouncer's transaction pooling.
    database_url_unpooled: str | None = None
    test_database_url: str | None = None
    # SecretStr keeps the key out of reprs, tracebacks and logs.
    secret_key: SecretStr = Field(min_length=32)
    # staging: a single-machine test deployment. Same safeguards as prod, except it
    # allows in-memory rate limits (fine for one process, wrong for several).
    env: Literal["dev", "test", "staging", "prod"] = "dev"
    # slowapi storage. memory:// is per-process, so limits don't hold across workers.
    rate_limit_storage_uri: str = "memory://"
    # Absolute site URL used in emailed links (password reset). No trailing slash.
    public_base_url: str = "http://127.0.0.1:8000"
    # Behind Fly.io's proxy every request comes from the proxy; the real visitor IP is
    # in the Fly-Client-IP header. Only enable when the app is reachable solely via Fly.
    trust_fly_client_ip: bool = False
    # Paystack (one-off payment to get matched). Whether payments are on, and the
    # price, are admin settings in the database (app/services/site_settings.py).
    paystack_secret_key: SecretStr | None = None
    # Password for /admin. Unset = the admin pages don't exist (404).
    admin_password: SecretStr | None = Field(default=None, min_length=12)
    paystack_api_base: str = "https://api.paystack.co"
    # Let search engines index the site. None = only in prod (test sites stay hidden).
    allow_indexing: bool | None = None
    # Run the 30-day phone deletion in the background each time the app starts
    # (app/background.py). For hosts without a separate scheduled job.
    purge_phones_on_startup: bool = False
    # Seconds to wait for a database connection; covers a scaled-to-zero Neon wake-up.
    database_connect_timeout: int = 20

    # Outgoing email (Brevo SMTP: smtp-relay.brevo.com:587, STARTTLS). When smtp_host
    # is unset outside prod, emails are printed to the console instead of sent.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    # Sender address verified in Brevo (Senders & IP), and the name shown with it.
    email_from: str | None = None
    email_from_name: str = "KitSwap"

    @field_validator("database_url", "database_url_unpooled", "test_database_url")
    @classmethod
    def _use_psycopg_driver(cls, url: str | None) -> str | None:
        """Hosts hand out postgres:// or postgresql:// URLs; SQLAlchemy needs the driver."""
        if url is None:
            return None
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url.removeprefix(prefix)
        return url

    @property
    def indexing_allowed(self) -> bool:
        if self.allow_indexing is not None:
            return self.allow_indexing
        return self.env == "prod"

    @property
    def migration_database_url(self) -> str:
        return self.database_url_unpooled or self.database_url

    @property
    def database_is_pooled(self) -> bool:
        """True for Neon's PgBouncer endpoint (hostname contains "-pooler")."""
        return "-pooler" in self.database_url

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password and self.email_from)

    @model_validator(mode="after")
    def _reject_insecure_deployments(self) -> Self:
        if self.env not in ("staging", "prod"):
            return self
        if self.env == "prod" and self.rate_limit_storage_uri.startswith("memory://"):
            raise ValueError("prod requires shared rate-limit storage (e.g. redis://)")
        if self.test_database_url is not None:
            raise ValueError(f"{self.env} must not configure TEST_DATABASE_URL (tests wipe it)")
        if not self.smtp_configured:
            raise ValueError(f"{self.env} requires SMTP settings (password-reset emails)")
        if not self.public_base_url.startswith("https://"):
            raise ValueError(f"{self.env} requires an https:// PUBLIC_BASE_URL (Secure cookies)")
        return self


@lru_cache
def get_settings() -> Settings:
    env_file = os.environ.get(ENV_FILE_VARIABLE, DEFAULT_ENV_FILE)
    return Settings(_env_file=env_file)  # pyright: ignore[reportCallIssue]  # required fields come from env
