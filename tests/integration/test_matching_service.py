"""Kits, matches, WhatsApp contact and swaps, against real Postgres.

Boots sizes are ordinals into the EU labels "35".."48" (4 = 39, 6 = 41); tolerance 1.
"""

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from itertools import count

import pytest
from sqlalchemy import Engine, delete
from sqlmodel import Session, col, select

from app.domain.errors import (
    CampEnded,
    InvalidSize,
    ItemAlreadyAdded,
    ItemAlreadySwapped,
    ItemNotFound,
    NoLongerAMatch,
    NotSwapped,
)
from app.domain.kit import Item, KitStatus
from app.models import Camp, Cohort, Event, EventType, Kit, LoginSession, User
from app.services.kits import add_item, set_received
from app.services.matches import contact_url, mark_swapped, reopen_swap
from app.services.signup import JoinRequest, join
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
TODAY = NOW.date()
BOOTS = Item.jungle_boots
_numbers = count(1)


def member(
    session: Session, ids: tuple[int, int], actual: int, received: int | None, item: Item = BOOTS
) -> int:
    """Sign up a member with one item; return their user id."""
    n = next(_numbers)
    request = JoinRequest(
        phone=f"0803{n:07d}",
        email=f"member{n}@example.com",
        password="camp kit 2026",
        camp_id=ids[0],
        cohort_id=ids[1],
        sizes={item: actual},
    )
    user_id = join(session, request, NOW).user_id
    if received is not None:
        set_received(session, user_id, item, received, NOW)
    return user_id


def kit_of(session: Session, user_id: int, item: Item = BOOTS) -> Kit:
    return session.exec(select(Kit).where(Kit.user_id == user_id, Kit.item == item)).one()


def kit_id(session: Session, user_id: int, item: Item = BOOTS) -> int:
    kit = kit_of(session, user_id, item)
    assert kit.id is not None
    return kit.id


def matches_for(session: Session, user_id: int, item: Item = BOOTS) -> list[int]:
    """Kit ids shown as matches under the user's item, in display order."""
    page = get_user_page(session, user_id, TODAY)
    row = next(row for row in page.kits if row.item == item)
    return [match.kit_id for match in row.matches]


def other_cohort(session: Session) -> int:
    cohort = Cohort(name="Other Stream", camp_starts=TODAY, camp_ends=TODAY + timedelta(days=21))
    session.add(cohort)
    session.flush()
    assert cohort.id is not None
    return cohort.id


# --- entering sizes ---


def test_received_size_sets_fits_or_open(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    fits = member(session, camp_id_and_open_cohort_id, actual=4, received=4)
    wrong = member(session, camp_id_and_open_cohort_id, actual=4, received=6)
    assert kit_of(session, fits).status == KitStatus.fits
    assert kit_of(session, wrong).status == KitStatus.open
    events = session.exec(select(Event).where(Event.type == EventType.received)).all()
    assert sorted(bool(e.payload["fits"]) for e in events) == [False, True]


def test_received_size_can_be_changed_until_swapped(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, actual=4, received=6)
    set_received(session, user_id, BOOTS, 4, NOW)
    assert kit_of(session, user_id).status == KitStatus.fits


def test_received_size_is_validated(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, actual=4, received=None)
    with pytest.raises(InvalidSize):
        set_received(session, user_id, BOOTS, 99, NOW)
    with pytest.raises(ItemNotFound):
        set_received(session, user_id, Item.khaki_jacket, 1, NOW)


def test_a_skipped_item_can_be_added_later(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, actual=4, received=None)
    page = get_user_page(session, user_id, TODAY)
    assert Item.khaki_jacket in [choice.item for choice in page.addable_items]

    add_item(session, user_id, Item.khaki_jacket, actual_size=2, received_size=3, now=NOW)

    jacket = kit_of(session, user_id, Item.khaki_jacket)
    assert (jacket.actual_size, jacket.received_size, jacket.status) == (2, 3, KitStatus.open)
    with pytest.raises(ItemAlreadyAdded):
        add_item(session, user_id, Item.khaki_jacket, actual_size=2, received_size=None, now=NOW)


# --- matches ---


def test_exact_and_near_matches_are_shown_exact_first(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    near = member(session, ids, actual=5, received=4)  # boots: one size off is fine
    exact = member(session, ids, actual=6, received=4)
    member(session, ids, actual=8, received=4)  # their size fits me, mine doesn't fit them
    member(session, ids, actual=6, received=2)  # mine fits them, theirs doesn't fit me
    member(session, ids, actual=6, received=6)  # fits them: not looking to swap

    assert matches_for(session, me) == [kit_id(session, exact), kit_id(session, near)]
    page = get_user_page(session, me, TODAY)
    first = page.kits[0].matches[0]
    assert (first.exact, first.their_received_label, first.their_actual_label) == (True, "39", "41")
    shown = session.exec(select(Event).where(Event.type == EventType.match_shown)).all()
    assert shown and shown[-1].payload == {"matches": 2}


def test_clothing_needs_an_exact_match(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    jacket = Item.khaki_jacket
    me = member(session, ids, actual=2, received=3, item=jacket)
    member(session, ids, actual=4, received=2, item=jacket)  # off by one: no
    exact = member(session, ids, actual=3, received=2, item=jacket)
    assert matches_for(session, me, jacket) == [kit_id(session, exact, jacket)]


def test_matches_stay_within_the_same_camp_and_batch_stream(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, cohort_id = camp_id_and_open_cohort_id
    other_camp = Camp(state="Elsewhere", name="Elsewhere")
    session.add(other_camp)
    session.flush()
    assert other_camp.id is not None
    me = member(session, (camp_id, cohort_id), actual=4, received=6)
    member(session, (other_camp.id, cohort_id), actual=6, received=4)
    member(session, (camp_id, other_cohort(session)), actual=6, received=4)
    assert matches_for(session, me) == []


def test_no_matches_without_an_open_item(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=4)  # fits
    member(session, ids, actual=6, received=4)
    assert matches_for(session, me) == []


def test_matching_closes_after_camp_ends(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    cohort = session.get(Cohort, ids[1])
    assert cohort is not None
    after_camp = cohort.camp_ends + timedelta(days=1)
    page = get_user_page(session, me, after_camp)
    assert page.matching_closed is True
    assert page.kits[0].matches == []
    with pytest.raises(CampEnded):
        contact_url(session, me, kit_id(session, them), after_camp)


# --- WhatsApp contact ---


def test_contact_url_goes_to_the_matched_persons_whatsapp(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    their_phone = session.get(User, them)
    assert their_phone is not None and their_phone.phone is not None

    url = contact_url(session, me, kit_id(session, them), TODAY)

    assert url.startswith(f"https://wa.me/{their_phone.phone.lstrip('+')}?text=")
    assert "jungle%20boots%20size%2041" in url
    clicks = session.exec(select(Event).where(Event.type == EventType.wa_click)).all()
    assert [click.user_id for click in clicks] == [me]


def test_contact_url_refuses_anyone_who_is_not_a_match(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    not_a_match = member(session, ids, actual=9, received=1)
    with pytest.raises(NoLongerAMatch):
        contact_url(session, me, kit_id(session, not_a_match), TODAY)
    with pytest.raises(NoLongerAMatch):
        contact_url(session, me, 999_999, TODAY)


def test_contact_url_refuses_a_user_whose_own_item_fits(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=4)  # nothing to swap
    them = member(session, ids, actual=6, received=4)
    with pytest.raises(NoLongerAMatch):
        contact_url(session, me, kit_id(session, them), TODAY)


# --- swaps ---


def test_marking_swapped_closes_both_items(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    third = member(session, ids, actual=6, received=4)

    mark_swapped(session, me, BOOTS, kit_id(session, them), NOW)

    mine, theirs = kit_of(session, me), kit_of(session, them)
    assert (mine.status, mine.swapped_with_user_id) == (KitStatus.swapped, them)
    assert (theirs.status, theirs.swapped_with_user_id) == (KitStatus.swapped, me)
    assert matches_for(session, third) == []  # both left everyone's lists
    assert get_user_page(session, them, TODAY).kits[0].status == KitStatus.swapped
    with pytest.raises(ItemAlreadySwapped):
        set_received(session, me, BOOTS, 4, NOW)


def test_swapping_with_someone_already_taken_fails(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    first = member(session, ids, actual=4, received=6)
    second = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    mark_swapped(session, first, BOOTS, kit_id(session, them), NOW)
    with pytest.raises(NoLongerAMatch):
        mark_swapped(session, second, BOOTS, kit_id(session, them), NOW)
    assert kit_of(session, second).status == KitStatus.open


def test_either_person_can_reopen_a_swap(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, actual=4, received=6)
    them = member(session, ids, actual=6, received=4)
    mark_swapped(session, me, BOOTS, kit_id(session, them), NOW)

    reopen_swap(session, them, BOOTS, NOW)

    for user_id in (me, them):
        kit = kit_of(session, user_id)
        assert (kit.status, kit.swapped_with_user_id) == (KitStatus.open, None)
    assert matches_for(session, me) == [kit_id(session, them)]
    types = [e.type for e in session.exec(select(Event).order_by(col(Event.id))).all()]
    assert EventType.swap_reopened in types
    assert EventType.swapped in types


def test_reopening_an_item_that_is_not_swapped_fails(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    me = member(session, camp_id_and_open_cohort_id, actual=4, received=6)
    with pytest.raises(NotSwapped):
        reopen_swap(session, me, BOOTS, NOW)


# --- concurrency: two people grab the same match at once ---


@pytest.fixture
def committed_cohort(test_engine: Engine) -> Iterator[tuple[int, int]]:
    with Session(test_engine) as setup:
        camp = Camp(state="Swapland", name="Swapland")
        cohort = Cohort(name="Swap Race", camp_starts=TODAY, camp_ends=TODAY + timedelta(days=21))
        setup.add(camp)
        setup.add(cohort)
        setup.commit()
        assert camp.id is not None and cohort.id is not None
        ids = (camp.id, cohort.id)
    yield ids
    with Session(test_engine) as cleanup:
        user_ids = select(User.id).where(User.cohort_id == ids[1])
        cleanup.exec(delete(Event).where(col(Event.user_id).in_(user_ids)))
        cleanup.exec(delete(LoginSession).where(col(LoginSession.user_id).in_(user_ids)))
        cleanup.exec(delete(User).where(col(User.cohort_id) == ids[1]))
        cleanup.exec(delete(Cohort).where(col(Cohort.id) == ids[1]))
        cleanup.exec(delete(Camp).where(col(Camp.id) == ids[0]))
        cleanup.commit()


def test_concurrent_swaps_for_the_same_person_have_one_winner(
    test_engine: Engine, committed_cohort: tuple[int, int]
) -> None:
    with Session(test_engine) as setup:
        racers = [member(setup, committed_cohort, actual=4, received=6) for _ in range(2)]
        them = member(setup, committed_cohort, actual=6, received=4)
        their_kit_id = kit_id(setup, them)
    start = threading.Barrier(2)
    outcomes: list[str] = []

    def swap(user_id: int) -> None:
        with Session(test_engine) as own_session:
            start.wait()
            try:
                mark_swapped(own_session, user_id, BOOTS, their_kit_id, NOW)
                outcomes.append("swapped")
            except NoLongerAMatch:
                outcomes.append("too late")

    threads = [threading.Thread(target=swap, args=(racer,)) for racer in racers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    assert sorted(outcomes) == ["swapped", "too late"]
    with Session(test_engine) as check:
        statuses = sorted(kit_of(check, racer).status for racer in racers)
        assert statuses == [KitStatus.open, KitStatus.swapped]


def test_items_needing_a_swap_are_listed_first(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, actual=4, received=4)  # boots fit
    add_item(session, user_id, Item.khaki_jacket, actual_size=2, received_size=None, now=NOW)
    add_item(session, user_id, Item.crested_vest, actual_size=1, received_size=3, now=NOW)
    statuses = [row.status for row in get_user_page(session, user_id, TODAY).kits]
    assert statuses == [KitStatus.open, KitStatus.pending, KitStatus.fits]
