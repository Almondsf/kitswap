"""A user's own kit rows: entering the size they were given, adding a skipped item."""

import logging
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.domain.errors import (
    InvalidSize,
    ItemAlreadyAdded,
    ItemAlreadySwapped,
    ItemNotFound,
)
from app.domain.kit import Item, KitStatus
from app.domain.sizes import is_valid_size
from app.models import EventType, Kit
from app.services.events import record_event

logger = logging.getLogger(__name__)


def own_kit(session: Session, user_id: int, item: Item) -> Kit:
    kit = session.exec(select(Kit).where(Kit.user_id == user_id, Kit.item == item)).first()
    if kit is None:
        raise ItemNotFound()
    return kit


def status_for(actual_size: int, received_size: int | None) -> KitStatus:
    """pending until a size is given; then fits, or open (needs a swap)."""
    if received_size is None:
        return KitStatus.pending
    if received_size == actual_size:
        return KitStatus.fits
    return KitStatus.open


def set_received(
    session: Session, user_id: int, item: Item, received_size: int, now: datetime
) -> None:
    """Record the size the user was given (also used for "It fits")."""
    if not is_valid_size(item, received_size):
        raise InvalidSize()
    kit = own_kit(session, user_id, item)
    if kit.status == KitStatus.swapped:
        raise ItemAlreadySwapped()
    kit.received_size = received_size
    kit.status = status_for(kit.actual_size, received_size)
    session.add(kit)
    fits = kit.status == KitStatus.fits
    record_event(session, user_id, EventType.received, {"item": item.value, "fits": fits}, at=now)
    session.commit()
    logger.info("received user_id=%s item=%s fits=%s", user_id, item.value, fits)


def add_item(
    session: Session,
    user_id: int,
    item: Item,
    *,
    actual_size: int,
    received_size: int | None,
    now: datetime,
) -> None:
    """Add an item skipped at sign-up, optionally with the size already given."""
    if not is_valid_size(item, actual_size):
        raise InvalidSize()
    if received_size is not None and not is_valid_size(item, received_size):
        raise InvalidSize()
    existing = session.exec(select(Kit.id).where(Kit.user_id == user_id, Kit.item == item)).first()
    if existing is not None:
        raise ItemAlreadyAdded()
    kit = Kit(
        user_id=user_id,
        item=item,
        actual_size=actual_size,
        received_size=received_size,
        status=status_for(actual_size, received_size),
    )
    session.add(kit)
    try:
        session.flush()
    except IntegrityError as error:  # a double-submitted form raced us
        session.rollback()
        raise ItemAlreadyAdded() from error
    if received_size is not None:
        fits = kit.status == KitStatus.fits
        record_event(
            session, user_id, EventType.received, {"item": item.value, "fits": fits}, at=now
        )
    session.commit()
    logger.info("item added user_id=%s item=%s", user_id, item.value)


def mark_fits(session: Session, user_id: int, item: Item, now: datetime) -> None:
    """The "It fits" button: the size given equals the user's own size."""
    kit = own_kit(session, user_id, item)
    set_received(session, user_id, item, kit.actual_size, now)
