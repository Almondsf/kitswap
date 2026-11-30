"""Database engine and the per-request session dependency."""

from collections.abc import Iterator

from sqlalchemy import Engine
from sqlmodel import Session, create_engine

from app.config import get_settings

# pool_pre_ping: the app is idle most of the time, then spikes; stale connections
# are checked and replaced instead of failing the first request after a quiet spell.
engine: Engine = create_engine(get_settings().database_url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session
