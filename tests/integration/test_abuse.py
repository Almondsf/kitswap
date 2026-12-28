"""Abuse protection: daily WhatsApp reveal limit and reporting matches."""

from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from sqlmodel import Session, select

from app.domain.errors import AlreadyReported, ContactLimitReached, NoLongerAMatch
from app.domain.kit import Item, KitStatus
from app.models import Kit, Report, ReportReason, User
from app.services.kits import set_received
from app.services.matches import CONTACTS_PER_DAY, contact_url
from app.services.moderation import (
    HIDE_AFTER_REPORTS,
    list_reported_users,
    report_match,
    unhide_user,
)
from app.services.signup import JoinRequest, join
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
TODAY = NOW.date()
BOOTS = Item.jungle_boots
_numbers = count(1)


def member(session: Session, ids: tuple[int, int], actual: int, received: int) -> int:
    n = next(_numbers)
    request = JoinRequest(phone=f"0806{n:07d}", email=f"abuse{n}@example.com",
                          password="camp kit 2026", camp_id=ids[0], cohort_id=ids[1],
                          sizes={BOOTS: actual})  # fmt: skip
    user_id = join(session, request, NOW).user_id
    set_received(session, user_id, BOOTS, received, NOW)
    return user_id


def kit_id(session: Session, user_id: int) -> int:
    kit = session.exec(select(Kit).where(Kit.user_id == user_id, Kit.item == BOOTS)).one()
    assert kit.id is not None
    return kit.id


def match_ids(session: Session, user_id: int) -> list[int]:
    row = next(r for r in get_user_page(session, user_id, TODAY).kits if r.item == BOOTS)
    return [m.kit_id for m in row.matches]


# --- daily WhatsApp reveal limit ---


def test_contacts_are_limited_per_day(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    # Enough exact matches to exceed the daily limit (boots tolerance lets 5/6/7 sizes match).
    others = [member(session, ids, actual=6, received=4) for _ in range(CONTACTS_PER_DAY + 1)]

    for other in others[:CONTACTS_PER_DAY]:
        contact_url(session, me, kit_id(session, other), TODAY, now=NOW)
    with pytest.raises(ContactLimitReached):
        contact_url(session, me, kit_id(session, others[-1]), TODAY, now=NOW)

    # Re-opening someone already contacted doesn't use up the allowance...
    assert contact_url(session, me, kit_id(session, others[0]), TODAY, now=NOW)
    # ...and the allowance comes back after 24 hours.
    later = NOW + timedelta(hours=24, minutes=1)
    assert contact_url(session, me, kit_id(session, others[-1]), TODAY, now=later)


# --- reporting ---


def test_report_hides_the_match_from_the_reporter(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    assert match_ids(session, me) == [kit_id(session, them)]

    report_match(session, me, kit_id(session, them), ReportReason.wrong_number, NOW)

    assert match_ids(session, me) == []
    stored = session.exec(select(Report)).one()
    assert (stored.reporter_user_id, stored.reported_user_id) == (me, them)
    with pytest.raises(NoLongerAMatch):
        contact_url(session, me, kit_id(session, them), TODAY, now=NOW)


def test_one_report_per_person(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    report_match(session, me, kit_id(session, them), ReportReason.abusive, NOW)
    with pytest.raises(AlreadyReported):
        report_match(session, me, kit_id(session, them), ReportReason.fake, NOW)


def test_only_a_current_match_can_be_reported(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    stranger = member(session, ids, actual=9, received=1)
    with pytest.raises(NoLongerAMatch):
        report_match(session, me, kit_id(session, stranger), ReportReason.fake, NOW)


def test_enough_reports_hide_an_account_from_everyone(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    suspect = member(session, ids, actual=6, received=4)
    reporters = [member(session, ids, actual=4, received=6) for _ in range(HIDE_AFTER_REPORTS)]
    bystander = member(session, ids, actual=4, received=6)
    suspect_kit = kit_id(session, suspect)
    assert suspect_kit in match_ids(session, bystander)

    for reporter in reporters:
        report_match(session, reporter, suspect_kit, ReportReason.wrong_number, NOW)

    hidden = session.get(User, suspect)
    assert hidden is not None and hidden.hidden_at is not None
    assert suspect_kit not in match_ids(session, bystander)  # gone for everyone
    assert match_ids(session, suspect) == []  # and they see nobody
    with pytest.raises(NoLongerAMatch):
        contact_url(session, suspect, kit_id(session, bystander), TODAY, now=NOW)


def test_one_report_alone_does_not_hide_an_account(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    suspect = member(session, ids, actual=6, received=4)
    reporter = member(session, ids, actual=4, received=6)
    bystander = member(session, ids, actual=4, received=6)
    report_match(session, reporter, kit_id(session, suspect), ReportReason.abusive, NOW)
    assert kit_id(session, suspect) in match_ids(session, bystander)


def test_admin_can_review_and_unhide(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    suspect = member(session, ids, actual=6, received=4)
    for _ in range(HIDE_AFTER_REPORTS):
        reporter = member(session, ids, actual=4, received=6)
        report_match(session, reporter, kit_id(session, suspect), ReportReason.fake, NOW)

    listed = list_reported_users(session)
    entry = next(e for e in listed if e.user_id == suspect)
    assert entry.report_count == HIDE_AFTER_REPORTS
    assert entry.hidden is True
    assert entry.reasons == {"fake": HIDE_AFTER_REPORTS}

    unhide_user(session, suspect)
    unhidden = session.get(User, suspect)
    assert unhidden is not None and unhidden.hidden_at is None
    kit = session.get(Kit, kit_id(session, suspect))
    assert kit is not None and kit.status == KitStatus.open
