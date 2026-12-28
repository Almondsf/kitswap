from datetime import date, timedelta

import pytest
from sqlmodel import Session, select

from app.domain.kit import Item, KitStatus
from app.models import Camp, Cohort, Kit, User
from app.services.retention import PHONE_RETENTION, purge_expired_phones
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

TODAY = date(2027, 3, 1)


def cohort_ending(session: Session, camp_ends: date, name: str) -> int:
    cohort = Cohort(name=name, camp_starts=camp_ends - timedelta(days=21), camp_ends=camp_ends)
    session.add(cohort)
    session.flush()
    assert cohort.id is not None
    return cohort.id


def user_in(session: Session, cohort_id: int, n: int) -> int:
    camp = session.exec(select(Camp).where(Camp.state == "Purgeland")).first()
    if camp is None:
        camp = Camp(state="Purgeland", name="Purgeland")
        session.add(camp)
        session.flush()
    assert camp.id is not None
    user = User(
        email=f"purge{n}@example.com",
        password_hash="x",
        phone=f"+23480300000{n:02d}",
        camp_id=camp.id,
        cohort_id=cohort_id,
    )
    session.add(user)
    session.flush()
    assert user.id is not None
    session.add(Kit(user_id=user.id, item=Item.jungle_boots, actual_size=4, received_size=6,
                    status=KitStatus.open))  # fmt: skip
    session.flush()
    return user.id


def phone_of(session: Session, user_id: int) -> str | None:
    session.expire_all()
    user = session.get(User, user_id)
    assert user is not None
    return user.phone


def test_phones_are_purged_only_after_the_retention_period(session: Session) -> None:
    long_ago = user_in(
        session, cohort_ending(session, TODAY - PHONE_RETENTION - timedelta(days=1), "Old"), 1
    )
    on_the_day = user_in(session, cohort_ending(session, TODAY - PHONE_RETENTION, "Edge"), 2)
    recent = user_in(session, cohort_ending(session, TODAY - timedelta(days=3), "Recent"), 3)
    in_camp = user_in(session, cohort_ending(session, TODAY + timedelta(days=10), "Running"), 4)

    purged = purge_expired_phones(session, TODAY)

    assert purged == 1
    assert phone_of(session, long_ago) is None
    for kept in (on_the_day, recent, in_camp):  # 30 full days are kept
        assert phone_of(session, kept) is not None


def test_purge_keeps_the_account_and_its_kit(session: Session) -> None:
    user_id = user_in(session, cohort_ending(session, TODAY - timedelta(days=60), "Old"), 5)
    purge_expired_phones(session, TODAY)

    user = session.get(User, user_id)
    assert user is not None and user.email == "purge5@example.com"
    kits = session.exec(select(Kit).where(Kit.user_id == user_id)).all()
    assert len(kits) == 1
    assert get_user_page(session, user_id, TODAY).kits[0].item == Item.jungle_boots


def test_purge_is_idempotent(session: Session) -> None:
    user_in(session, cohort_ending(session, TODAY - timedelta(days=60), "Old"), 6)
    assert purge_expired_phones(session, TODAY) == 1
    assert purge_expired_phones(session, TODAY) == 0


def test_dry_run_counts_without_changing_anything(session: Session) -> None:
    user_id = user_in(session, cohort_ending(session, TODAY - timedelta(days=60), "Old"), 7)
    assert purge_expired_phones(session, TODAY, dry_run=True) == 1
    assert phone_of(session, user_id) is not None
