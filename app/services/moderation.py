"""Reporting matches and reviewing reported accounts.

A user can report someone who is currently their match (wrong number, abusive, fake).
From then on neither sees the other (see matches.require_match). An account reported
by HIDE_AFTER_REPORTS different people is hidden from everyone's matches and can no
longer open WhatsApp chats, until an admin reviews it (scripts/reports.py).
"""

import logging
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.domain.errors import AlreadyReported, NoLongerAMatch
from app.models import EventType, Report, ReportReason, User
from app.services.events import record_event
from app.services.matches import load_pair, require_match

logger = logging.getLogger(__name__)

HIDE_AFTER_REPORTS = 2


@dataclass(frozen=True)
class ReportedUser:
    """Admin view: ids and counts only, never phone numbers or emails."""

    user_id: int
    report_count: int
    hidden: bool
    reasons: dict[str, int]
    last_report_at: datetime


def report_match(
    session: Session, reporter_id: int, their_kit_id: int, reason: ReportReason, now: datetime
) -> None:
    me, my_kit, their_kit, them = load_pair(session, reporter_id, their_kit_id)
    if _already_reported(session, reporter_id, them.id):
        raise AlreadyReported()
    require_match(session, me, my_kit, them, their_kit)
    assert them.id is not None
    session.add(Report(reporter_user_id=reporter_id, reported_user_id=them.id, reason=reason))
    try:
        session.flush()
    except IntegrityError as error:  # double-submitted form
        session.rollback()
        raise AlreadyReported() from error
    record_event(session, reporter_id, EventType.reported, {"reason": reason.value}, at=now)
    if _report_count(session, them.id) >= HIDE_AFTER_REPORTS and them.hidden_at is None:
        them.hidden_at = now
        session.add(them)
        logger.warning("account hidden after reports user_id=%s", them.id)
    session.commit()
    logger.info("report reporter_user_id=%s reported_user_id=%s", reporter_id, them.id)


def list_reported_users(session: Session) -> list[ReportedUser]:
    reports = session.exec(select(Report).order_by(col(Report.created_at))).all()
    by_user: dict[int, list[Report]] = {}
    for report in reports:
        by_user.setdefault(report.reported_user_id, []).append(report)
    result = []
    for user_id, user_reports in by_user.items():
        user = session.get(User, user_id)
        result.append(
            ReportedUser(
                user_id=user_id,
                report_count=len(user_reports),
                hidden=bool(user and user.hidden_at),
                reasons=dict(Counter(r.reason.value for r in user_reports)),
                last_report_at=user_reports[-1].created_at,
            )
        )
    result.sort(key=lambda entry: (not entry.hidden, -entry.report_count))
    return result


def unhide_user(session: Session, user_id: int) -> int:
    """Clear the hidden flag and the reports against the user; returns reports cleared.

    Clearing the reports matters: otherwise a single new report would re-hide them.
    """
    user = session.get(User, user_id)
    if user is None:
        raise NoLongerAMatch()
    user.hidden_at = None
    session.add(user)
    cleared = session.exec(delete(Report).where(col(Report.reported_user_id) == user_id))
    session.commit()
    logger.info("account unhidden user_id=%s reports_cleared=%s", user_id, cleared.rowcount)
    return cleared.rowcount


def _already_reported(session: Session, reporter_id: int, reported_id: int | None) -> bool:
    found = session.exec(
        select(Report.id).where(
            Report.reporter_user_id == reporter_id, Report.reported_user_id == reported_id
        )
    ).first()
    return found is not None


def _report_count(session: Session, user_id: int) -> int:
    return session.exec(
        select(func.count(func.distinct(Report.reporter_user_id))).where(
            Report.reported_user_id == user_id
        )
    ).one()
