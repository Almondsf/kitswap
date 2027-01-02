"""Admin: numbers to track, and the few things the owner can change.

Shows ids, emails (for payment support) and counts. Never phone numbers.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func
from sqlmodel import Session, col, select
from sqlmodel.sql.expression import SelectOfScalar

from app.domain.cohorts import InvalidCohort
from app.domain.email import normalize_email
from app.domain.errors import AdminInputError, InvalidEmail
from app.domain.kit import KitStatus
from app.models import (
    Camp,
    Cohort,
    Event,
    EventType,
    Kit,
    Payment,
    PaymentStatus,
    Report,
    User,
)
from app.models._types import utc_now
from app.services.events import record_event
from app.services.seed import add_cohort
from app.services.site_settings import get_site_settings

logger = logging.getLogger(__name__)

MIN_PRICE_NAIRA = 50
MAX_PRICE_NAIRA = 100_000


# --- dashboard ---------------------------------------------------------------


@dataclass(frozen=True)
class CohortStats:
    name: str
    users: int
    paid: int
    revenue_naira: int
    swaps: int


@dataclass(frozen=True)
class CampStats:
    name: str
    users: int
    paid: int


@dataclass(frozen=True)
class Dashboard:
    users: int
    paid_users: int
    revenue_naira: int
    signups_7d: int
    items_needing_swap: int
    matches_shown: int
    chats_opened: int
    swaps: int
    open_reports: int
    hidden_accounts: int
    cohorts: list[CohortStats]
    camps: list[CampStats]


def dashboard(session: Session, now: datetime) -> Dashboard:
    revenue_by_cohort = dict(
        session.exec(
            select(User.cohort_id, func.coalesce(func.sum(Payment.amount_kobo), 0))
            .join(Payment, col(Payment.user_id) == col(User.id))
            .where(Payment.status == PaymentStatus.paid)
            .group_by(col(User.cohort_id))
        ).all()
    )
    swaps_by_cohort = dict(
        session.exec(
            select(User.cohort_id, func.count())
            .join(Kit, col(Kit.user_id) == col(User.id))
            .where(Kit.status == KitStatus.swapped)
            .group_by(col(User.cohort_id))
        ).all()
    )
    cohort_rows = session.exec(
        select(Cohort.id, Cohort.name, func.count(col(User.id)), func.count(col(User.paid_at)))
        .join(User, col(User.cohort_id) == col(Cohort.id), isouter=True)
        .group_by(col(Cohort.id), col(Cohort.name))
        .order_by(col(Cohort.camp_starts).desc())
    ).all()
    cohorts = [
        CohortStats(
            name=name,
            users=users,
            paid=paid,
            revenue_naira=int(revenue_by_cohort.get(cohort_id or 0, 0)) // 100,
            swaps=swaps_by_cohort.get(cohort_id or 0, 0) // 2,  # each swap closes two kits
        )
        for cohort_id, name, users, paid in cohort_rows
    ]
    camp_rows = session.exec(
        select(Camp.name, func.count(col(User.id)), func.count(col(User.paid_at)))
        .join(User, col(User.camp_id) == col(Camp.id))
        .group_by(col(Camp.name))
        .order_by(func.count(col(User.id)).desc())
    ).all()
    return Dashboard(
        users=_count(session, select(func.count()).select_from(User)),
        paid_users=_count(
            session, select(func.count()).select_from(User).where(col(User.paid_at).is_not(None))
        ),
        revenue_naira=sum(c.revenue_naira for c in cohorts),
        signups_7d=_count(
            session,
            select(func.count())
            .select_from(User)
            .where(col(User.created_at) >= now - timedelta(days=7)),
        ),
        items_needing_swap=_count(
            session, select(func.count()).select_from(Kit).where(Kit.status == KitStatus.open)
        ),
        matches_shown=_events(session, EventType.match_shown),
        chats_opened=_events(session, EventType.wa_click),
        swaps=sum(c.swaps for c in cohorts),
        open_reports=_count(session, select(func.count()).select_from(Report)),
        hidden_accounts=_count(
            session, select(func.count()).select_from(User).where(col(User.hidden_at).is_not(None))
        ),
        cohorts=cohorts,
        camps=[CampStats(name, users, paid) for name, users, paid in camp_rows],
    )


def _count(session: Session, statement: SelectOfScalar[int]) -> int:
    return session.exec(statement).one()


def _events(session: Session, event_type: EventType) -> int:
    return _count(session, select(func.count()).select_from(Event).where(Event.type == event_type))


# --- payment settings ----------------------------------------------------------


def update_payment_settings(
    session: Session, *, enabled: bool, price_naira: int, paystack_configured: bool
) -> None:
    if not MIN_PRICE_NAIRA <= price_naira <= MAX_PRICE_NAIRA:
        raise AdminInputError(f"Price must be between ₦{MIN_PRICE_NAIRA} and ₦{MAX_PRICE_NAIRA:,}.")
    if enabled and not paystack_configured:
        raise AdminInputError("Add PAYSTACK_SECRET_KEY to the server before switching payments on.")
    settings = get_site_settings(session)
    settings.payments_enabled = enabled
    settings.match_price_naira = price_naira
    settings.updated_at = utc_now()
    session.add(settings)
    session.commit()
    logger.warning("admin: payments_enabled=%s price_naira=%s", enabled, price_naira)


# --- batches and camps -----------------------------------------------------------


@dataclass(frozen=True)
class CohortRow:
    id: int
    name: str
    camp_starts: date
    camp_ends: date
    users: int


def list_cohorts(session: Session) -> list[CohortRow]:
    rows = session.exec(
        select(Cohort, func.count(col(User.id)))
        .join(User, col(User.cohort_id) == col(Cohort.id), isouter=True)
        .group_by(col(Cohort.id))
        .order_by(col(Cohort.camp_starts).desc())
    ).all()
    return [CohortRow(c.id or 0, c.name, c.camp_starts, c.camp_ends, users) for c, users in rows]


def save_cohort(
    session: Session, year: int, batch: str, stream: int, camp_starts: date, camp_ends: date
) -> str:
    try:
        _, name = add_cohort(session, year, batch, stream, camp_starts, camp_ends)
    except InvalidCohort as error:
        raise AdminInputError(f"Couldn't save the batch: {error}.") from error
    logger.warning("admin: saved cohort %s", name)
    return name


@dataclass(frozen=True)
class CampRow:
    id: int
    state: str
    name: str


def list_camps(session: Session) -> list[CampRow]:
    camps = session.exec(select(Camp).order_by(col(Camp.state))).all()
    return [CampRow(c.id or 0, c.state, c.name) for c in camps]


def rename_camp(session: Session, camp_id: int, name: str) -> None:
    clean = " ".join(name.split())
    if not 2 <= len(clean) <= 120:
        raise AdminInputError("Camp names need 2 to 120 characters.")
    camp = session.get(Camp, camp_id)
    if camp is None:
        raise AdminInputError("That camp doesn't exist.")
    camp.name = clean
    session.add(camp)
    session.commit()
    logger.warning("admin: renamed camp id=%s", camp_id)


# --- payment support -------------------------------------------------------------


@dataclass(frozen=True)
class PaymentRow:
    reference: str
    amount_naira: int
    status: str
    created_at: datetime
    paid_at: datetime | None


@dataclass(frozen=True)
class AccountView:
    user_id: int
    email: str
    cohort_name: str
    paid_at: datetime | None
    hidden: bool
    payments: list[PaymentRow]


def find_account(session: Session, query: str) -> AccountView | None:
    """Look up an account by email, payment reference, or "user:<id>"."""
    query = query.strip()
    user: User | None = None
    if query.startswith("user:") and query[5:].isdigit():
        user = session.get(User, int(query[5:]))
    elif "@" in query:
        try:
            user = session.exec(select(User).where(User.email == normalize_email(query))).first()
        except InvalidEmail:
            return None
    elif query:
        payment = session.exec(select(Payment).where(Payment.reference == query)).first()
        user = session.get(User, payment.user_id) if payment else None
    if user is None or user.id is None:
        return None
    cohort = session.get(Cohort, user.cohort_id)
    payments = session.exec(
        select(Payment).where(Payment.user_id == user.id).order_by(col(Payment.created_at).desc())
    ).all()
    return AccountView(
        user_id=user.id,
        email=user.email,
        cohort_name=cohort.name if cohort else "",
        paid_at=user.paid_at,
        hidden=user.hidden_at is not None,
        payments=[
            PaymentRow(p.reference, p.amount_kobo // 100, p.status.value, p.created_at, p.paid_at)
            for p in payments
        ],
    )


def mark_paid_manually(session: Session, user_id: int, now: datetime) -> None:
    """For support cases (e.g. paid by bank transfer outside Paystack). Idempotent."""
    user = session.get(User, user_id)
    if user is None or user.id is None:
        raise AdminInputError("That account doesn't exist.")
    if user.paid_at is not None:
        return
    price = get_site_settings(session).match_price_naira
    session.add(
        Payment(
            user_id=user.id,
            reference="manual_" + secrets.token_hex(8),
            amount_kobo=price * 100,
            status=PaymentStatus.paid,
            paid_at=now,
        )
    )
    user.paid_at = now
    session.add(user)
    record_event(session, user.id, EventType.paid, {"amount_naira": price, "manual": True}, at=now)
    session.commit()
    logger.warning("admin: marked paid manually user_id=%s", user.id)
