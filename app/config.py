"""Application settings. The only module allowed to read environment variables.

Settings fail fast: a deploy with insecure configuration refuses to start rather
than running insecurely (see docs/engineering-practices.md).
"""

import os
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Tests point this at .env.test so a developer's local .env never changes test results.
ENV_FILE_VARIABLE = "KITSWAP_ENV_FILE"
DEFAULT_ENV_FILE = ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file_encoding="utf-8", extra="ignore")

    database_url: str
    test_database_url: str | None = None
    # SecretStr keeps the key out of reprs, tracebacks and logs.
    secret_key: SecretStr = Field(min_length=32)
    env: Literal["dev", "test", "prod"] = "dev"
    # slowapi storage. memory:// is per-process, so limits don't hold across workers.
    rate_limit_storage_uri: str = "memory://"
    # Absolute site URL used in emailed links (password reset). No trailing slash.
    public_base_url: str = "http://127.0.0.1:8000"

    # Outgoing email (Brevo SMTP: smtp-relay.brevo.com:587, STARTTLS). When smtp_host
    # is unset outside prod, emails are printed to the console instead of sent.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    # Sender address verified in Brevo (Senders & IP), and the name shown with it.
    email_from: str | None = None
    email_from_name: str = "KitSwap"

    @property
    def smtp_configured(self) -> bool:
        return bool(self.smtp_host and self.smtp_user and self.smtp_password and self.email_from)

    @model_validator(mode="after")
    def _reject_insecure_production(self) -> Self:
        if self.env != "prod":
            return self
        if self.rate_limit_storage_uri.startswith("memory://"):
            raise ValueError("prod requires shared rate-limit storage (e.g. redis://)")
        if self.test_database_url is not None:
            raise ValueError("prod must not configure TEST_DATABASE_URL (tests wipe it)")
        if not self.smtp_configured:
            raise ValueError("prod requires SMTP settings (password-reset emails)")
        if not self.public_base_url.startswith("https://"):
            raise ValueError("prod requires an https:// PUBLIC_BASE_URL (cookies are Secure)")
        return self


@lru_cache
def get_settings() -> Settings:
    env_file = os.environ.get(ENV_FILE_VARIABLE, DEFAULT_ENV_FILE)
    return Settings(_env_file=env_file)  # pyright: ignore[reportCallIssue]  # required fields come from env
