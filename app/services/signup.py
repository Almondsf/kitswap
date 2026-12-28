"""Sign-up: the /join use case and the choices its form offers."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.domain.email import normalize_email
from app.domain.errors import (
    CohortClosed,
    EmailAlreadyRegistered,
    InvalidSize,
    NoItemsGiven,
    PhoneAlreadyRegistered,
    UnknownCamp,
    UnknownCohort,
)
from app.domain.kit import Item
from app.domain.passwords import hash_password, validate_password
from app.domain.phone import normalize_phone
from app.domain.sizes import ITEM_NAMES, SIZE_LABELS, is_valid_size
from app.models import Camp, Cohort, EventType, Kit, User
from app.services.auth import start_session
from app.services.events import record_event

logger = logging.getLogger(__name__)

PHONE_UNIQUE_CONSTRAINT = "uq_user_cohort_id_phone"
EMAIL_UNIQUE_CONSTRAINT = "uq_user_email"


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
    email: str
    password: str
    camp_id: int | None
    cohort_id: int | None
    sizes: Mapping[Item, int | None]  # None = item skipped


@dataclass(frozen=True)
class JoinResult:
    user_id: int
    session_token: str  # goes into the login cookie; never stored or logged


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


def join(session: Session, request: JoinRequest, now: datetime) -> JoinResult:
    phone = normalize_phone(request.phone)
    email = normalize_email(request.email)
    validate_password(request.password)
    camp_id = _require_camp(session, request.camp_id)
    cohort_id = _require_open_cohort(session, request.cohort_id, now.date())
    sizes = _chosen_sizes(request.sizes)
    if _phone_taken(session, cohort_id, phone):
        raise PhoneAlreadyRegistered()
    if _email_taken(session, email):
        raise EmailAlreadyRegistered()

    user = User(
        email=email,
        password_hash=hash_password(request.password),
        phone=phone,
        camp_id=camp_id,
        cohort_id=cohort_id,
    )
    session.add(user)
    _flush_user(session)
    assert user.id is not None
    for item, size in sizes.items():
        session.add(Kit(user_id=user.id, item=item, actual_size=size))
    session_token = start_session(session, user.id, now)
    record_event(session, user.id, EventType.signup, {"items": len(sizes)})
    session.commit()
    logger.info("signup user_id=%s items=%s", user.id, len(sizes))
    return JoinResult(user_id=user.id, session_token=session_token)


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


def _email_taken(session: Session, email: str) -> bool:
    return session.exec(select(User.id).where(User.email == email)).first() is not None


def _flush_user(session: Session) -> None:
    """Insert the user now; a concurrent duplicate signup loses here."""
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        if PHONE_UNIQUE_CONSTRAINT in str(error.orig):
            raise PhoneAlreadyRegistered() from error
        if EMAIL_UNIQUE_CONSTRAINT in str(error.orig):
            raise EmailAlreadyRegistered() from error
        raise
