"""Work the app does for itself in the background.

Startup phone purge: on hosts where a separate scheduled job is impractical (Fly's free
plan allows only 3 machines), the app runs the 30-day phone deletion each time it
starts. The deployment sleeps when idle and wakes on visits, so this runs whenever the
app is in use. The purge is idempotent and cheap, and runs in a daemon thread so a
sleeping database never delays the first request. Enabled by PURGE_PHONES_ON_STARTUP.
"""

import logging
import threading
from datetime import UTC, datetime

from sqlmodel import Session

from app.db import engine
from app.services.retention import purge_expired_phones

logger = logging.getLogger(__name__)


def _purge_once() -> None:
    with Session(engine) as session:
        purge_expired_phones(session, datetime.now(UTC).date())


def _run_safely() -> None:
    try:
        _purge_once()
    except Exception as error:  # a background failure must never take the app down
        # Type only: database errors can echo connection details.
        logger.error("startup phone purge failed error=%s", type(error).__name__)


def start_startup_purge(*, enabled: bool) -> threading.Thread | None:
    if not enabled:
        return None
    thread = threading.Thread(target=_run_safely, name="startup-phone-purge", daemon=True)
    thread.start()
    return thread
