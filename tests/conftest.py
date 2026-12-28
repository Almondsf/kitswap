"""Shared fixtures. Integration tests run against a real Postgres test database.

Schema: the `public` schema is dropped once per run, then Alembic runs upgrade ->
downgrade to base -> upgrade, so every run proves the migrations work in both directions.
Isolation: each test runs inside an outer transaction that is rolled back afterwards.
The session uses savepoints, so code under test may call commit() safely.
"""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, make_url, text
from sqlmodel import Session, create_engine

from app.config import ENV_FILE_VARIABLE, get_settings

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ALEMBIC_INI = PROJECT_ROOT / "alembic.ini"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

# Load .env.test, never the developer's .env. Must run before anything calls
# get_settings(); conftest is imported before any test module.
os.environ[ENV_FILE_VARIABLE] = str(PROJECT_ROOT / ".env.test")
get_settings.cache_clear()


def _test_database_url() -> str:
    settings = get_settings()
    url = settings.test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set; skipping integration tests")
    if url == settings.database_url:
        pytest.exit("TEST_DATABASE_URL must differ from DATABASE_URL (it gets wiped)")
    # The fixture drops the whole public schema, so only accept an obviously
    # disposable local database. Print host/db only: the URL holds a password.
    parsed = make_url(url)
    if parsed.host not in LOCAL_HOSTS or not (parsed.database or "").endswith("_test"):
        pytest.exit(
            f"Refusing to wipe {parsed.host}/{parsed.database}: TEST_DATABASE_URL must be "
            "a local database whose name ends in _test"
        )
    return url


def _migrate_round_trip(url: str) -> None:
    """upgrade -> downgrade to base -> upgrade, so every run proves both directions."""
    config = Config(str(ALEMBIC_INI))
    # configparser treats % as interpolation; escape it for URL-encoded passwords.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    config.attributes["configure_logger"] = False
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def test_engine() -> Iterator[Engine]:
    url = _test_database_url()
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    _migrate_round_trip(url)
    yield engine
    engine.dispose()


@pytest.fixture
def session(test_engine: Engine) -> Iterator[Session]:
    with test_engine.connect() as connection:
        outer = connection.begin()
        db_session = Session(bind=connection, join_transaction_mode="create_savepoint")
        try:
            yield db_session
        finally:
            db_session.close()
            outer.rollback()


@pytest.fixture
def camp_id_and_open_cohort_id(session: Session) -> tuple[int, int]:
    """A camp and a cohort whose camp is running today, inside the test transaction."""
    from datetime import UTC, datetime, timedelta

    from app.models import Camp, Cohort

    today = datetime.now(UTC).date()
    camp = Camp(state="Testland", name="Testland")
    cohort = Cohort(
        name="Open Test Cohort", camp_starts=today, camp_ends=today + timedelta(days=21)
    )
    session.add(camp)
    session.add(cohort)
    session.flush()
    assert camp.id is not None
    assert cohort.id is not None
    return camp.id, cohort.id
