from datetime import date

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.domain.kit import Item, KitStatus
from app.models import Camp, Cohort, Kit, User
from app.services.seed import (
    STATES,
    TEST_COHORT_NAME,
    TEST_COHORT_NAMES,
    add_cohort,
    seed_reference_data,
)

pytestmark = pytest.mark.integration


def _make_user(session: Session) -> int:
    """Create a camp, cohort and user; return the user id."""
    camp = Camp(state="Testland", name="Testland")
    cohort = Cohort(name="Test 2026 A", camp_starts=date(2026, 1, 1), camp_ends=date(2026, 1, 22))
    session.add(camp)
    session.add(cohort)
    session.flush()
    assert camp.id is not None
    assert cohort.id is not None
    user = User(
        email="t@example.com",
        password_hash="x",
        phone="+2348030000000",
        camp_id=camp.id,
        cohort_id=cohort.id,
    )
    session.add(user)
    session.flush()
    assert user.id is not None
    return user.id


def test_user_with_kits_round_trips(session: Session) -> None:
    user_id = _make_user(session)
    session.add(Kit(user_id=user_id, item=Item.jungle_boots, actual_size=4, received_size=6))
    session.add(Kit(user_id=user_id, item=Item.khaki_jacket, actual_size=2))
    session.commit()
    session.expire_all()

    kits = session.exec(select(Kit).where(Kit.user_id == user_id).order_by(col(Kit.id))).all()

    assert [k.item for k in kits] == [Item.jungle_boots, Item.khaki_jacket]
    assert [(k.actual_size, k.received_size) for k in kits] == [(4, 6), (2, None)]
    assert all(k.status == KitStatus.pending for k in kits)
    assert all(k.created_at.tzinfo is not None for k in kits)


def test_enums_are_stored_as_lowercase_values(session: Session) -> None:
    user_id = _make_user(session)
    session.add(Kit(user_id=user_id, item=Item.canvas_shoes, actual_size=3))
    session.flush()

    rows = session.connection().execute(
        text("SELECT item::text, status::text FROM kit WHERE user_id = :user_id"),
        {"user_id": user_id},
    )
    assert tuple(rows.one()) == ("canvas_shoes", "pending")


def test_one_kit_row_per_user_and_item(session: Session) -> None:
    user_id = _make_user(session)
    session.add(Kit(user_id=user_id, item=Item.crested_vest, actual_size=1))
    session.flush()
    session.add(Kit(user_id=user_id, item=Item.crested_vest, actual_size=2))
    with pytest.raises(IntegrityError, match="uq_kit_user_id_item"):
        session.flush()


def test_seed_is_idempotent(session: Session) -> None:
    first = seed_reference_data(session, today=date(2026, 11, 25))
    second = seed_reference_data(session, today=date(2026, 11, 26))
    for name in TEST_COHORT_NAMES:
        assert session.exec(select(Cohort).where(Cohort.name == name)).one()

    assert first.camp_count == second.camp_count == len(STATES) == 37
    assert first.test_cohort_id == second.test_cohort_id
    cohort = session.exec(select(Cohort).where(Cohort.name == TEST_COHORT_NAME)).one()
    assert cohort.camp_starts == date(2026, 11, 26)


def test_add_cohort_builds_the_name_and_updates_dates_on_rerun(session: Session) -> None:
    first_id, name = add_cohort(session, 2027, "a", 1, date(2027, 1, 14), date(2027, 2, 3))
    assert name == "2027 Batch A Stream 1"
    second_id, _ = add_cohort(session, 2027, "A", 1, date(2027, 1, 15), date(2027, 2, 4))
    assert first_id == second_id
    cohort = session.get(Cohort, first_id)
    assert cohort is not None
    assert (cohort.camp_starts, cohort.camp_ends) == (date(2027, 1, 15), date(2027, 2, 4))
