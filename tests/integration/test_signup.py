import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, delete
from sqlmodel import Session, col, select

from app.domain.errors import (
    CohortClosed,
    DomainError,
    EmailAlreadyRegistered,
    InvalidEmail,
    InvalidPhone,
    InvalidSize,
    NoItemsGiven,
    PhoneAlreadyRegistered,
    UnknownCamp,
    UnknownCohort,
    WeakPassword,
)
from app.domain.kit import Item, KitStatus
from app.domain.passwords import verify_password
from app.models import Camp, Cohort, Event, EventType, Kit, LoginSession, User
from app.services.auth import user_id_for_session
from app.services.signup import JoinRequest, join, list_join_options

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
TODAY = NOW.date()
PHONE = "0803 123 4567"
EMAIL = "Ada@Example.com"
PASSWORD = "camp kit 2026"


def request_for(
    camp_id: int,
    cohort_id: int,
    sizes: dict[Item, int | None] | None = None,
    phone: str = PHONE,
    email: str = EMAIL,
    password: str = PASSWORD,
) -> JoinRequest:
    return JoinRequest(
        phone=phone,
        email=email,
        password=password,
        camp_id=camp_id,
        cohort_id=cohort_id,
        sizes=sizes if sizes is not None else {Item.jungle_boots: 4, Item.khaki_jacket: 2},
    )


def test_join_creates_user_kits_event_and_logs_in(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    result = join(session, request_for(camp_id, cohort_id), NOW)

    user = session.get(User, result.user_id)
    assert user is not None
    assert user.phone == "+2348031234567"
    assert user.email == "ada@example.com"
    assert PASSWORD not in user.password_hash
    assert verify_password(user.password_hash, PASSWORD)
    assert user_id_for_session(session, result.session_token, NOW) == result.user_id
    kits = session.exec(select(Kit).where(Kit.user_id == result.user_id)).all()
    assert {(k.item, k.actual_size, k.status) for k in kits} == {
        (Item.jungle_boots, 4, KitStatus.pending),
        (Item.khaki_jacket, 2, KitStatus.pending),
    }
    events = session.exec(select(Event).where(Event.user_id == result.user_id)).all()
    assert [(e.type, e.payload) for e in events] == [(EventType.signup, {"items": 2})]


def test_only_the_session_token_hash_is_stored(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    result = join(session, request_for(*camp_id_and_open_cohort_id), NOW)
    stored = session.exec(select(LoginSession).where(LoginSession.user_id == result.user_id)).one()
    assert stored.token_hash != result.session_token
    assert result.session_token not in stored.token_hash


def test_skipped_items_get_no_kit_row(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sizes: dict[Item, int | None] = {Item.canvas_shoes: 3, Item.crested_vest: None}
    result = join(session, request_for(*camp_id_and_open_cohort_id, sizes=sizes), NOW)
    kits = session.exec(select(Kit).where(Kit.user_id == result.user_id)).all()
    assert [k.item for k in kits] == [Item.canvas_shoes]


@pytest.mark.parametrize(
    ("overrides", "error"),
    [
        ({"sizes": dict.fromkeys(Item)}, NoItemsGiven),
        ({"sizes": {Item.jungle_boots: 99}}, InvalidSize),
        ({"sizes": {Item.jungle_boots: -1}}, InvalidSize),
        ({"phone": "12345"}, InvalidPhone),
        ({"email": "not-an-email"}, InvalidEmail),
        ({"password": "short"}, WeakPassword),
    ],
)
def test_invalid_input_is_rejected(
    session: Session,
    camp_id_and_open_cohort_id: tuple[int, int],
    overrides: dict[str, object],
    error: type[DomainError],
) -> None:
    with pytest.raises(error):
        join(session, replace(request_for(*camp_id_and_open_cohort_id), **overrides), NOW)


def test_unknown_camp_and_cohort_are_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    with pytest.raises(UnknownCamp):
        join(session, request_for(999_999, cohort_id), NOW)
    with pytest.raises(UnknownCohort):
        join(session, request_for(camp_id, 999_999), NOW)


def test_ended_cohort_is_closed(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    cohort = session.get(Cohort, cohort_id)
    assert cohort is not None
    after_camp = datetime.combine(cohort.camp_ends + timedelta(days=1), NOW.timetz())
    with pytest.raises(CohortClosed):
        join(session, request_for(camp_id, cohort_id), after_camp)


def test_duplicate_phone_in_same_cohort_is_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    join(session, request_for(*camp_id_and_open_cohort_id), NOW)
    with pytest.raises(PhoneAlreadyRegistered):
        join(
            session,
            request_for(*camp_id_and_open_cohort_id, phone="+2348031234567", email="b@b.com"),
            NOW,
        )


def test_duplicate_email_is_rejected_case_insensitively(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    join(session, request_for(*camp_id_and_open_cohort_id), NOW)
    with pytest.raises(EmailAlreadyRegistered):
        join(
            session,
            request_for(*camp_id_and_open_cohort_id, phone="08099999999", email="ADA@example.COM"),
            NOW,
        )


def test_join_options_list_only_cohorts_not_yet_ended(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    _, open_cohort_id = camp_id_and_open_cohort_id
    ended = Cohort(name="Ended Cohort", camp_starts=TODAY - timedelta(days=60),
                   camp_ends=TODAY - timedelta(days=1))  # fmt: skip
    session.add(ended)
    session.flush()

    options = list_join_options(session, TODAY)

    cohort_ids = [cohort.id for cohort in options.cohorts]
    assert open_cohort_id in cohort_ids
    assert ended.id not in cohort_ids
    assert [choice.item for choice in options.items] == list(Item)


# --- Concurrency: two signups for one phone at the same moment ---


@pytest.fixture
def committed_cohort(test_engine: Engine) -> Iterator[tuple[int, int]]:
    """Camp + cohort committed for real, so two sessions can see them; cleaned up after."""
    with Session(test_engine) as setup:
        camp = Camp(state="Raceland", name="Raceland")
        cohort = Cohort(name="Race Cohort", camp_starts=TODAY,
                        camp_ends=TODAY + timedelta(days=21))  # fmt: skip
        setup.add(camp)
        setup.add(cohort)
        setup.commit()
        assert camp.id is not None
        assert cohort.id is not None
        ids = (camp.id, cohort.id)
    yield ids
    with Session(test_engine) as cleanup:
        user_ids = select(User.id).where(User.cohort_id == ids[1])
        cleanup.exec(delete(Event).where(col(Event.user_id).in_(user_ids)))
        cleanup.exec(delete(User).where(col(User.cohort_id) == ids[1]))
        cleanup.exec(delete(Cohort).where(col(Cohort.id) == ids[1]))
        cleanup.exec(delete(Camp).where(col(Camp.id) == ids[0]))
        cleanup.commit()


def test_concurrent_duplicate_signups_create_exactly_one_user(
    test_engine: Engine, committed_cohort: tuple[int, int]
) -> None:
    camp_id, cohort_id = committed_cohort
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def sign_up(email: str) -> None:
        with Session(test_engine) as own_session:
            start.wait()
            try:
                join(own_session, request_for(camp_id, cohort_id, email=email), NOW)
                outcomes.append("joined")
            except PhoneAlreadyRegistered:
                outcomes.append("rejected")

    # Same phone, different emails: only the phone constraint can stop the second.
    threads = [threading.Thread(target=sign_up, args=(f"racer{n}@example.com",)) for n in (1, 2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["joined", "rejected"]
    with Session(test_engine) as check:
        users = check.exec(select(User).where(User.cohort_id == cohort_id)).all()
        assert len(users) == 1
