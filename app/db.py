"""Database engine and the per-request session dependency."""

from collections.abc import Iterator

from sqlalchemy import Engine
from sqlmodel import Session, create_engine

from app.config import get_settings

# pool_pre_ping: the app is idle most of the time, then spikes; stale connections
# are checked and replaced instead of failing the first request after a quiet spell.
# connect_timeout: a scaled-to-zero database (e.g. Neon) may take a moment to wake.
# Small pool: one process, light spiky load, and hosted free tiers cap connections.
_settings = get_settings()
engine: Engine = create_engine(
    _settings.database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=5,
    connect_args={"connect_timeout": _settings.database_connect_timeout},
)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
