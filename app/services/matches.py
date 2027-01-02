"""Finding swap partners, WhatsApp contact, and marking or reopening swaps.

The matching rules themselves are the pure functions in app.domain.matching; this
module only loads the candidates (same camp, same cohort, same item, open) and
applies them. Phone numbers leave this module only inside a wa.me URL, and only
for a pair that is a mutual match right now.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import CompoundSelect
from sqlmodel import Session, col, select

from app.domain.errors import (
    CampEnded,
    ContactLimitReached,
    NoLongerAMatch,
    NotSwapped,
    PaymentRequired,
)
from app.domain.kit import Item, KitStatus, KitView
from app.domain.matching import is_mutual_match, match_distance, match_sort_key
from app.domain.sizes import ITEM_NAMES, SIZE_TOLERANCE, size_label
from app.domain.whatsapp import contact_message, wa_me_url
from app.models import Cohort, Event, EventType, Kit, Report, User
from app.models._types import utc_now
from app.services import billing
from app.services.events import record_event
from app.services.kits import own_kit, status_for

logger = logging.getLogger(__name__)

MAX_MATCHES_SHOWN = 10
# Different people a user may open WhatsApp chats with per rolling 24 hours. Real users
# need a handful; the cap stops anyone collecting phone numbers in bulk.
CONTACTS_PER_DAY = 10
CONTACT_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class MatchCard:
    """What a user sees about a match: sizes only, never a phone number."""

    kit_id: int
    their_actual_label: str
    their_received_label: str
    exact: bool


def kit_view(kit: Kit, user: User) -> KitView:
    if kit.id is None or user.id is None:
        raise ValueError("kit_view needs saved rows")
    return KitView(
        kit_id=kit.id,
        user_id=user.id,
        camp_id=user.camp_id,
        cohort_id=user.cohort_id,
        item=kit.item,
        actual_size=kit.actual_size,
        received_size=kit.received_size,
        status=kit.status,
    )


def camp_has_ended(session: Session, user: User, today: date) -> bool:
    cohort = session.get(Cohort, user.cohort_id)
    return cohort is None or cohort.camp_ends < today


def find_matches(session: Session, me: User, my_kit: Kit) -> list[MatchCard]:
    """Mutual matches for one of my kits, exact first, then earliest entry."""
    if not billing.has_access(session, me):
        return []
    return _mutual_matches(session, me, my_kit)


def count_waiting_matches(session: Session, me: User, my_kit: Kit) -> int:
    """How many matches an unpaid user would see after paying (no identities)."""
    return len(_mutual_matches(session, me, my_kit))


def _mutual_matches(session: Session, me: User, my_kit: Kit) -> list[MatchCard]:
    if my_kit.status != KitStatus.open or me.hidden_at is not None:
        return []
    mine = kit_view(my_kit, me)
    tolerance = SIZE_TOLERANCE[my_kit.item]
    matches = [
        theirs
        for theirs in _candidate_views(session, me, my_kit.item)
        if is_mutual_match(mine, theirs, tolerance)
    ]
    matches.sort(key=lambda theirs: match_sort_key(mine, theirs))
    return [_card(mine, theirs) for theirs in matches[:MAX_MATCHES_SHOWN]]


def contact_url(
    session: Session,
    user_id: int,
    their_kit_id: int,
    today: date,
    *,
    now: datetime | None = None,
) -> str:
    """The wa.me link for a current match; records the click.

    At most CONTACTS_PER_DAY different people per 24 hours; re-opening a chat with
    someone already contacted in that window doesn't count again.
    """
    now = now or utc_now()
    me, my_kit, their_kit, them = load_pair(session, user_id, their_kit_id)
    if camp_has_ended(session, me, today):
        raise CampEnded()
    require_match(session, me, my_kit, them, their_kit)
    if them.phone is None:
        raise NoLongerAMatch()
    _check_contact_allowance(session, user_id, their_kit_id, now)
    record_event(
        session,
        user_id,
        EventType.wa_click,
        {"item": my_kit.item.value, "kit_id": their_kit_id},
        at=now,
    )
    session.commit()
    logger.info("wa_click user_id=%s item=%s", user_id, my_kit.item.value)
    message = contact_message(
        ITEM_NAMES[my_kit.item],
        size_label(my_kit.item, my_kit.actual_size),
        size_label(my_kit.item, _received(my_kit)),
    )
    return wa_me_url(them.phone, message)


def mark_swapped(
    session: Session, user_id: int, item: Item, their_kit_id: int, now: datetime
) -> None:
    """Close both items at once. The first of two competing swaps wins.

    Both kit rows are locked in id order (no deadlock when two people mark the
    same swap at the same moment), then re-checked: whoever locks second sees the
    other kit already swapped and gets NoLongerAMatch.
    """
    me = _user(session, user_id)
    if camp_has_ended(session, me, now.date()):
        raise CampEnded()
    my_kit = own_kit(session, user_id, item)
    _lock_kits(session, my_kit.id, their_kit_id)
    their_kit = session.get(Kit, their_kit_id, populate_existing=True)
    them = session.get(User, their_kit.user_id) if their_kit else None
    session.refresh(my_kit)
    if their_kit is None or them is None:
        session.rollback()
        raise NoLongerAMatch()
    try:
        require_match(session, me, my_kit, them, their_kit)
    except NoLongerAMatch:
        session.rollback()
        raise
    my_kit.status, my_kit.swapped_with_user_id = KitStatus.swapped, them.id
    their_kit.status, their_kit.swapped_with_user_id = KitStatus.swapped, me.id
    session.add(my_kit)
    session.add(their_kit)
    record_event(session, user_id, EventType.swapped, {"item": item.value}, at=now)
    session.commit()
    logger.info("swapped user_id=%s partner_user_id=%s item=%s", user_id, them.id, item.value)


def reopen_swap(session: Session, user_id: int, item: Item, now: datetime) -> None:
    """Undo a swap that didn't happen. Either person may do it; both items reopen."""
    my_kit = own_kit(session, user_id, item)
    if my_kit.status != KitStatus.swapped:
        raise NotSwapped()
    partner_kit = _partner_kit(session, my_kit, user_id)
    _lock_kits(session, my_kit.id, partner_kit.id if partner_kit else None)
    for kit in (my_kit, partner_kit):
        if kit is None:
            continue
        session.refresh(kit)
        if kit.status != KitStatus.swapped:
            continue
        kit.status = status_for(kit.actual_size, kit.received_size)
        kit.swapped_with_user_id = None
        session.add(kit)
    record_event(session, user_id, EventType.swap_reopened, {"item": item.value}, at=now)
    session.commit()
    logger.info("swap reopened user_id=%s item=%s", user_id, item.value)


# --- helpers ---


def _candidate_views(session: Session, me: User, item: Item) -> list[KitView]:
    rows = session.exec(
        select(Kit, User)
        .join(User, col(Kit.user_id) == col(User.id))
        .where(
            User.camp_id == me.camp_id,
            User.cohort_id == me.cohort_id,
            Kit.item == item,
            Kit.status == KitStatus.open,
            Kit.user_id != me.id,
            col(User.phone).is_not(None),  # purged numbers can't be contacted
            col(User.hidden_at).is_(None),  # hidden after repeated reports
            col(User.id).not_in(_blocked_user_ids(me)),
            *_paid_only(session),
        )
    ).all()
    return [kit_view(kit, user) for kit, user in rows]


def _paid_only(session: Session) -> tuple[ColumnElement[bool], ...]:
    """While payments are on, only users who have paid are in the matching pool."""
    if billing.payments_required(session):
        return (col(User.paid_at).is_not(None),)
    return ()


def _card(mine: KitView, theirs: KitView) -> MatchCard:
    return MatchCard(
        kit_id=theirs.kit_id,
        their_actual_label=size_label(theirs.item, theirs.actual_size),
        their_received_label=size_label(theirs.item, _received_view(theirs)),
        exact=match_distance(mine, theirs) == 0,
    )


def require_match(session: Session, me: User, my_kit: Kit, them: User, their_kit: Kit) -> None:
    """Raise unless the two kits match, both sides have access, and neither is blocked."""
    if not billing.has_access(session, me):
        raise PaymentRequired()
    if not billing.has_access(session, them):
        raise NoLongerAMatch()
    mine, theirs = kit_view(my_kit, me), kit_view(their_kit, them)
    if not is_mutual_match(mine, theirs, SIZE_TOLERANCE[my_kit.item]):
        raise NoLongerAMatch()
    if me.hidden_at is not None or them.hidden_at is not None:
        raise NoLongerAMatch()
    if _reported_either_way(session, me, them):
        raise NoLongerAMatch()


def _blocked_user_ids(me: User) -> CompoundSelect:
    """Users I reported, and users who reported me: neither sees the other again."""
    reported_by_me = select(Report.reported_user_id).where(Report.reporter_user_id == me.id)
    reported_me = select(Report.reporter_user_id).where(Report.reported_user_id == me.id)
    return reported_by_me.union(reported_me)


def _reported_either_way(session: Session, me: User, them: User) -> bool:
    found = session.exec(
        select(Report.id).where(
            ((Report.reporter_user_id == me.id) & (Report.reported_user_id == them.id))
            | ((Report.reporter_user_id == them.id) & (Report.reported_user_id == me.id))
        )
    ).first()
    return found is not None


def _check_contact_allowance(
    session: Session, user_id: int, their_kit_id: int, now: datetime
) -> None:
    payloads = session.exec(
        select(Event.payload).where(
            Event.user_id == user_id,
            Event.type == EventType.wa_click,
            col(Event.created_at) > now - CONTACT_WINDOW,
            col(Event.created_at) <= now,
        )
    ).all()
    contacted = {payload.get("kit_id") for payload in payloads}
    if their_kit_id in contacted:
        return
    if len(contacted - {None}) >= CONTACTS_PER_DAY:
        raise ContactLimitReached()


def load_pair(session: Session, user_id: int, their_kit_id: int) -> tuple[User, Kit, Kit, User]:
    me = _user(session, user_id)
    their_kit = session.get(Kit, their_kit_id)
    if their_kit is None:
        raise NoLongerAMatch()
    them = session.get(User, their_kit.user_id)
    my_kit = session.exec(
        select(Kit).where(Kit.user_id == user_id, Kit.item == their_kit.item)
    ).first()
    if them is None or my_kit is None:
        raise NoLongerAMatch()
    return me, my_kit, their_kit, them


def _user(session: Session, user_id: int) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise NoLongerAMatch()
    return user


def _partner_kit(session: Session, my_kit: Kit, user_id: int) -> Kit | None:
    if my_kit.swapped_with_user_id is None:
        return None
    return session.exec(
        select(Kit).where(
            Kit.user_id == my_kit.swapped_with_user_id,
            Kit.item == my_kit.item,
            Kit.swapped_with_user_id == user_id,
        )
    ).first()


def _lock_kits(session: Session, *kit_ids: int | None) -> None:
    """SELECT ... FOR UPDATE on the given kits, always in id order."""
    ids = sorted({kit_id for kit_id in kit_ids if kit_id is not None})
    session.exec(select(Kit.id).where(col(Kit.id).in_(ids)).order_by(col(Kit.id)).with_for_update())


def _received(kit: Kit) -> int:
    if kit.received_size is None:
        raise NoLongerAMatch()
    return kit.received_size


def _received_view(kit: KitView) -> int:
    if kit.received_size is None:
        raise ValueError("an open kit always has a received size")
    return kit.received_size
