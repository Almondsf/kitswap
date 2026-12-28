"""Data retention: phone numbers are deleted 30 days after the cohort's camp ends.

Only the phone number is cleared. The account, email, kits and events stay, so
metrics keep working and the user can still log in and see their history. A NULL
phone is already excluded from matching and WhatsApp contact, and never collides
with the one-phone-per-cohort constraint.

Run daily: `uv run python -m scripts.purge_phones` (see README).
"""

import logging
from datetime import date, timedelta

from sqlalchemy import func, update
from sqlmodel import Session, col, select

from app.models import Cohort, User

logger = logging.getLogger(__name__)

PHONE_RETENTION = timedelta(days=30)


def purge_expired_phones(session: Session, today: date, *, dry_run: bool = False) -> int:
    """Clear phones whose cohort's camp ended more than 30 full days ago.

    Returns how many numbers were (or, with dry_run, would be) cleared.
    Idempotent: a second run the same day clears nothing.
    """
    cutoff = today - PHONE_RETENTION
    expired_cohorts = select(Cohort.id).where(col(Cohort.camp_ends) < cutoff)
    has_expired_phone = (
        col(User.phone).is_not(None),
        col(User.cohort_id).in_(expired_cohorts),
    )
    if dry_run:
        return session.exec(select(func.count()).select_from(User).where(*has_expired_phone)).one()
    result = session.exec(update(User).where(*has_expired_phone).values(phone=None))
    session.commit()
    purged = result.rowcount
    logger.info("phone purge cleared=%s cutoff=%s", purged, cutoff)
    return purged
