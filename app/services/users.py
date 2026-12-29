"""The user's own page: their kit rows, matches for open items, and addable items."""

from dataclasses import dataclass, field
from datetime import date

from sqlmodel import Session, col, select

from app.domain.errors import NotLoggedIn
from app.domain.kit import Item, KitStatus
from app.domain.sizes import ITEM_NAMES, SIZE_LABELS, size_label
from app.models import Camp, Cohort, EventType, Kit, User
from app.services import billing
from app.services.events import record_event
from app.services.matches import (
    MatchCard,
    camp_has_ended,
    count_waiting_matches,
    find_matches,
)

_DISPLAY_ORDER = {KitStatus.open: 0, KitStatus.pending: 1, KitStatus.fits: 2, KitStatus.swapped: 3}


@dataclass(frozen=True)
class ItemOption:
    item: Item
    name: str
    labels: tuple[str, ...]  # index = size ordinal


@dataclass(frozen=True)
class KitRow:
    item: Item
    name: str
    labels: tuple[str, ...]
    actual_size: int
    actual_label: str
    received_size: int | None
    received_label: str | None
    status: KitStatus
    matches: list[MatchCard] = field(default_factory=list)
    # Unpaid users (payments on): how many matches are waiting for them, not who.
    locked_match_count: int = 0


@dataclass(frozen=True)
class UserPage:
    user_id: int
    camp_name: str
    cohort_name: str
    kits: list[KitRow]
    addable_items: list[ItemOption]
    matching_closed: bool
    payment_required: bool = False
    price_naira: int = 0


def get_user_page(session: Session, user_id: int, today: date) -> UserPage:
    user = session.get(User, user_id)
    if user is None or user.id is None:
        raise NotLoggedIn()
    camp = session.get(Camp, user.camp_id)
    cohort = session.get(Cohort, user.cohort_id)
    kits = session.exec(select(Kit).where(Kit.user_id == user.id).order_by(col(Kit.id))).all()
    closed = camp_has_ended(session, user, today)
    locked = not billing.has_access(session, user)
    rows = [_row_for(session, user, kit, closed=closed, locked=locked) for kit in kits]
    # What needs attention first: swaps to make, then sizes to enter, then the rest.
    rows.sort(key=lambda row: _DISPLAY_ORDER[row.status])
    _record_matches_shown(session, user.id, rows)
    have = {kit.item for kit in kits}
    return UserPage(
        user_id=user.id,
        camp_name=camp.name if camp else "",
        cohort_name=cohort.name if cohort else "",
        kits=rows,
        addable_items=[
            ItemOption(item=item, name=ITEM_NAMES[item], labels=SIZE_LABELS[item])
            for item in Item
            if item not in have
        ],
        matching_closed=closed,
        payment_required=locked,
        price_naira=billing.price_naira(session),
    )


def _row_for(session: Session, user: User, kit: Kit, *, closed: bool, locked: bool) -> KitRow:
    if closed:
        return _kit_row(kit, [])
    if locked:
        return _kit_row(kit, [], locked_count=count_waiting_matches(session, user, kit))
    return _kit_row(kit, find_matches(session, user, kit))


def _kit_row(kit: Kit, matches: list[MatchCard], *, locked_count: int = 0) -> KitRow:
    received = kit.received_size
    return KitRow(
        item=kit.item,
        name=ITEM_NAMES[kit.item],
        labels=SIZE_LABELS[kit.item],
        actual_size=kit.actual_size,
        actual_label=size_label(kit.item, kit.actual_size),
        received_size=received,
        received_label=size_label(kit.item, received) if received is not None else None,
        status=kit.status,
        matches=matches,
        locked_match_count=locked_count,
    )


def _record_matches_shown(session: Session, user_id: int, rows: list[KitRow]) -> None:
    """One event per page view that had anything to show, for match metrics."""
    shown = sum(len(row.matches) for row in rows)
    if not shown:
        return
    record_event(session, user_id, EventType.match_shown, {"matches": shown})
    session.commit()
