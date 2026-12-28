import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import Engine, delete
from sqlmodel import Session, col, select

from app.domain.errors import (
    CohortClosed,
    InvalidPhone,
    InvalidSize,
    NoItemsGiven,
    PhoneAlreadyRegistered,
    UnknownCamp,
    UnknownCohort,
)
from app.domain.kit import Item, KitStatus
from app.models import Camp, Cohort, Event, EventType, Kit, User
from app.services.identity import hash_secret
from app.services.signup import JoinRequest, join, list_join_options

pytestmark = pytest.mark.integration

TODAY = datetime.now(UTC).date()
PHONE = "0803 123 4567"


def request_for(
    camp_id: int, cohort_id: int, sizes: dict[Item, int | None] | None = None, phone: str = PHONE
) -> JoinRequest:
    return JoinRequest(
        phone=phone,
        camp_id=camp_id,
        cohort_id=cohort_id,
        sizes=sizes if sizes is not None else {Item.jungle_boots: 4, Item.khaki_jacket: 2},
    )


def test_join_creates_user_kits_and_signup_event(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    result = join(session, request_for(camp_id, cohort_id), TODAY)

    user = session.get(User, result.user_id)
    assert user is not None
    assert user.phone == "+2348031234567"
    assert user.token_hash == hash_secret(result.token)
    assert result.token not in user.token_hash  # only the hash is stored
    kits = session.exec(select(Kit).where(Kit.user_id == result.user_id)).all()
    assert {(k.item, k.actual_size, k.status) for k in kits} == {
        (Item.jungle_boots, 4, KitStatus.pending),
        (Item.khaki_jacket, 2, KitStatus.pending),
    }
    events = session.exec(select(Event).where(Event.user_id == result.user_id)).all()
    assert [(e.type, e.payload) for e in events] == [(EventType.signup, {"items": 2})]


def test_skipped_items_get_no_kit_row(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    sizes: dict[Item, int | None] = {Item.canvas_shoes: 3, Item.crested_vest: None}
    result = join(session, request_for(camp_id, cohort_id, sizes), TODAY)
    kits = session.exec(select(Kit).where(Kit.user_id == result.user_id)).all()
    assert [k.item for k in kits] == [Item.canvas_shoes]


def test_at_least_one_item_is_required(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    with pytest.raises(NoItemsGiven):
        join(session, request_for(camp_id, cohort_id, {item: None for item in Item}), TODAY)


@pytest.mark.parametrize("bad_size", [-1, 99])
def test_out_of_range_size_is_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], bad_size: int
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    with pytest.raises(InvalidSize):
        join(session, request_for(camp_id, cohort_id, {Item.jungle_boots: bad_size}), TODAY)


def test_invalid_phone_is_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    with pytest.raises(InvalidPhone):
        join(session, request_for(camp_id, cohort_id, phone="12345"), TODAY)


def test_unknown_camp_and_cohort_are_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    with pytest.raises(UnknownCamp):
        join(session, request_for(999_999, cohort_id), TODAY)
    with pytest.raises(UnknownCohort):
        join(session, request_for(camp_id, 999_999), TODAY)


def test_ended_cohort_is_closed(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    cohort = session.get(Cohort, cohort_id)
    assert cohort is not None
    after_camp = cohort.camp_ends + timedelta(days=1)
    with pytest.raises(CohortClosed):
        join(session, request_for(camp_id, cohort_id), after_camp)


def test_duplicate_phone_in_same_cohort_is_rejected(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    join(session, request_for(camp_id, cohort_id), TODAY)
    with pytest.raises(PhoneAlreadyRegistered):
        # Same number, typed differently.
        join(session, request_for(camp_id, cohort_id, phone="+2348031234567"), TODAY)


def test_same_phone_may_join_a_different_cohort(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    other = Cohort(name="Other Cohort", camp_starts=TODAY, camp_ends=TODAY + timedelta(days=21))
    session.add(other)
    session.flush()
    assert other.id is not None
    join(session, request_for(camp_id, cohort_id), TODAY)
    join(session, request_for(camp_id, other.id), TODAY)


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
    assert "Testland" in [camp.name for camp in options.camps]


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

    def sign_up() -> None:
        with Session(test_engine) as own_session:
            start.wait()
            try:
                join(own_session, request_for(camp_id, cohort_id), TODAY)
                outcomes.append("joined")
            except PhoneAlreadyRegistered:
                outcomes.append("rejected")

    threads = [threading.Thread(target=sign_up) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["joined", "rejected"]
    with Session(test_engine) as check:
        users = check.exec(select(User).where(User.cohort_id == cohort_id)).all()
        assert len(users) == 1
