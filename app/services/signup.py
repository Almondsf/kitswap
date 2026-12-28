"""Sign-up: the /join use case and the choices its form offers."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.domain.credentials import new_token
from app.domain.errors import (
    CohortClosed,
    InvalidSize,
    NoItemsGiven,
    PhoneAlreadyRegistered,
    UnknownCamp,
    UnknownCohort,
)
from app.domain.kit import Item
from app.domain.phone import normalize_phone
from app.domain.sizes import ITEM_NAMES, SIZE_LABELS, is_valid_size
from app.models import Camp, Cohort, EventType, Kit, User
from app.services.events import record_event
from app.services.identity import hash_secret

logger = logging.getLogger(__name__)

PHONE_UNIQUE_CONSTRAINT = "uq_user_cohort_id_phone"


@dataclass(frozen=True)
class Option:
    id: int
    name: str


@dataclass(frozen=True)
class ItemChoice:
    item: Item
    name: str
    labels: tuple[str, ...]  # index = size ordinal


@dataclass(frozen=True)
class JoinOptions:
    camps: list[Option]
    cohorts: list[Option]
    items: list[ItemChoice]


@dataclass(frozen=True)
class JoinRequest:
    phone: str
    camp_id: int | None
    cohort_id: int | None
    sizes: Mapping[Item, int | None]  # None = item skipped


@dataclass(frozen=True)
class JoinResult:
    user_id: int
    token: str  # shown to the user once via redirect/cookie; never stored or logged


def list_join_options(session: Session, today: date) -> JoinOptions:
    camps = session.exec(select(Camp).order_by(Camp.name)).all()
    cohorts = session.exec(
        select(Cohort).where(Cohort.camp_ends >= today).order_by(col(Cohort.camp_starts))
    ).all()
    return JoinOptions(
        camps=[Option(id=camp.id, name=camp.name) for camp in camps if camp.id is not None],
        cohorts=[Option(id=c.id, name=c.name) for c in cohorts if c.id is not None],
        items=[ItemChoice(item=i, name=ITEM_NAMES[i], labels=SIZE_LABELS[i]) for i in Item],
    )


def join(session: Session, request: JoinRequest, today: date) -> JoinResult:
    phone = normalize_phone(request.phone)
    camp_id = _require_camp(session, request.camp_id)
    cohort_id = _require_open_cohort(session, request.cohort_id, today)
    sizes = _chosen_sizes(request.sizes)
    if _phone_taken(session, cohort_id, phone):
        raise PhoneAlreadyRegistered()

    token = new_token()
    user = User(token_hash=hash_secret(token), phone=phone, camp_id=camp_id, cohort_id=cohort_id)
    session.add(user)
    _flush_user(session)
    assert user.id is not None
    for item, size in sizes.items():
        session.add(Kit(user_id=user.id, item=item, actual_size=size))
    record_event(session, user.id, EventType.signup, {"items": len(sizes)})
    session.commit()
    logger.info("signup user_id=%s items=%s", user.id, len(sizes))
    return JoinResult(user_id=user.id, token=token)


def _require_camp(session: Session, camp_id: int | None) -> int:
    camp = session.get(Camp, camp_id) if camp_id is not None else None
    if camp is None or camp.id is None:
        raise UnknownCamp()
    return camp.id


def _require_open_cohort(session: Session, cohort_id: int | None, today: date) -> int:
    cohort = session.get(Cohort, cohort_id) if cohort_id is not None else None
    if cohort is None or cohort.id is None:
        raise UnknownCohort()
    if cohort.camp_ends < today:
        raise CohortClosed()
    return cohort.id


def _chosen_sizes(sizes: Mapping[Item, int | None]) -> dict[Item, int]:
    chosen: dict[Item, int] = {}
    for item, size in sizes.items():
        if size is None:
            continue
        if not is_valid_size(item, size):
            raise InvalidSize()
        chosen[item] = size
    if not chosen:
        raise NoItemsGiven()
    return chosen


def _phone_taken(session: Session, cohort_id: int, phone: str) -> bool:
    existing = session.exec(
        select(User.id).where(User.cohort_id == cohort_id, User.phone == phone)
    ).first()
    return existing is not None


def _flush_user(session: Session) -> None:
    """Insert the user now; a concurrent signup for the same phone loses here."""
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        if PHONE_UNIQUE_CONSTRAINT in str(error.orig):
            raise PhoneAlreadyRegistered() from error
        raise
