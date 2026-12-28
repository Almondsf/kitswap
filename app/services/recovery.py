"""Recovery codes: issue one from the user's page, redeem it with phone + code.

Phone numbers are unique per cohort, not globally, so a phone can belong to several
users (different cohorts). The code tells them apart. Failures are counted per user
from `recovery_failed` events, so lockout needs no extra table.
"""

import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, col, select

from app.domain.credentials import new_recovery_code, new_token, normalize_recovery_code
from app.domain.errors import RecoveryFailed, RecoveryLocked
from app.domain.phone import normalize_phone
from app.models import Event, EventType, User
from app.services.events import record_event
from app.services.identity import find_user_by_token, hash_secret

logger = logging.getLogger(__name__)

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_WINDOW = timedelta(hours=1)


@dataclass(frozen=True)
class RecoveryResult:
    user_id: int
    token: str


def issue_recovery_code(session: Session, token: str) -> str:
    """Create a fresh one-time code for the token's user, replacing any earlier one."""
    user = find_user_by_token(session, token)
    code = new_recovery_code()
    user.recovery_code_hash = hash_secret(normalize_recovery_code(code))
    session.add(user)
    session.commit()
    logger.info("recovery code issued user_id=%s", user.id)
    return code


def recover(session: Session, raw_phone: str, raw_code: str, now: datetime) -> RecoveryResult:
    phone = normalize_phone(raw_phone)
    code_hash = hash_secret(normalize_recovery_code(raw_code))
    candidates = session.exec(select(User).where(User.phone == phone)).all()
    unlocked = [user for user in candidates if not _is_locked(session, user, now)]
    if candidates and not unlocked:
        raise RecoveryLocked()

    for user in unlocked:
        if _code_matches(user, code_hash):
            return _rotate_token(session, user)

    for user in unlocked:
        record_event(session, user.id, EventType.recovery_failed)
    session.commit()
    raise RecoveryFailed()


def _code_matches(user: User, code_hash: str) -> bool:
    if user.recovery_code_hash is None:
        return False
    return hmac.compare_digest(user.recovery_code_hash, code_hash)


def _is_locked(session: Session, user: User, now: datetime) -> bool:
    failures = session.exec(
        select(func.count())
        .select_from(Event)
        .where(
            Event.user_id == user.id,
            Event.type == EventType.recovery_failed,
            col(Event.created_at) >= now - LOCKOUT_WINDOW,
        )
    ).one()
    return failures >= MAX_FAILED_ATTEMPTS


def _rotate_token(session: Session, user: User) -> RecoveryResult:
    """New token (old link dies) and the used code is cleared (single use)."""
    assert user.id is not None
    token = new_token()
    user.token_hash = hash_secret(token)
    user.recovery_code_hash = None
    session.add(user)
    record_event(session, user.id, EventType.recovered)
    session.commit()
    logger.info("recovered user_id=%s", user.id)
    return RecoveryResult(user_id=user.id, token=token)
