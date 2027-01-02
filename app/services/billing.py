"""One-off payment to get matched (₦300 by default, via Paystack).

Sign-up and entering sizes are free. While payments are switched on (admin page,
stored in site_settings), only users who have paid
are in the matching pool, and only they can open WhatsApp chats; unpaid users see how
many matches are waiting, not who. One payment covers everything for that account.

A payment is confirmed only after asking Paystack directly (verify API) and checking
status, amount and currency; the callback redirect and the webhook both lead here, so
a closed browser tab can't lose a payment and duplicate notifications are harmless.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, select

from app.domain.errors import AlreadyPaid, NotLoggedIn, PaymentNotConfirmed, PaymentUnavailable
from app.mail import OutgoingEmail
from app.models import EventType, Payment, PaymentStatus, User
from app.paystack import GatewayError, PaymentGateway
from app.services.events import record_event
from app.services.site_settings import get_site_settings

logger = logging.getLogger(__name__)

CURRENCY = "NGN"
REFERENCE_PREFIX = "ks_"


@dataclass(frozen=True)
class Pricing:
    enabled: bool
    price_naira: int


@dataclass(frozen=True)
class PaymentResult:
    user_id: int
    email: str
    amount_naira: int
    newly_paid: bool  # False when this payment was already confirmed earlier


def payments_required(session: Session) -> bool:
    return get_site_settings(session).payments_enabled


def price_naira(session: Session) -> int:
    return get_site_settings(session).match_price_naira


def pricing(session: Session) -> Pricing:
    settings = get_site_settings(session)
    return Pricing(enabled=settings.payments_enabled, price_naira=settings.match_price_naira)


def receipt_email(result: PaymentResult) -> OutgoingEmail:
    body = (
        f"Thanks! We've received your one-off payment of ₦{result.amount_naira}.\n\n"
        "You're now in the KitSwap matching pool. Open KitSwap to see who can swap with "
        "you and chat on WhatsApp.\n\n"
        "This payment covers all your kit items for this camp. There's nothing else to pay."
    )
    return OutgoingEmail(to=result.email, subject="KitSwap payment received", body=body)


def has_access(session: Session, user: User) -> bool:
    """Can this user be matched and open chats?"""
    return user.paid_at is not None or not payments_required(session)


def start_checkout(
    session: Session, user_id: int, gateway: PaymentGateway, callback_url: str
) -> str:
    """Record a pending payment and return Paystack's checkout URL."""
    user = session.get(User, user_id)
    if user is None:
        raise NotLoggedIn()
    if user.paid_at is not None:
        raise AlreadyPaid()
    amount_kobo = price_naira(session) * 100  # Paystack amounts are in kobo
    reference = REFERENCE_PREFIX + secrets.token_hex(12)
    session.add(Payment(user_id=user_id, reference=reference, amount_kobo=amount_kobo))
    session.commit()
    try:
        url = gateway.initialize(
            email=user.email,
            amount_kobo=amount_kobo,
            reference=reference,
            callback_url=callback_url,
        )
    except GatewayError as error:
        logger.error("checkout failed user_id=%s error=%s", user_id, error)
        raise PaymentUnavailable() from error
    logger.info("checkout started user_id=%s reference=%s", user_id, reference)
    return url


def confirm_payment(
    session: Session, reference: str, gateway: PaymentGateway, now: datetime
) -> PaymentResult:
    """Confirm with Paystack and unlock the user. Safe to call any number of times."""
    payment = session.exec(
        select(Payment).where(Payment.reference == reference).with_for_update()
    ).first()
    if payment is None:
        logger.warning("confirm for unknown reference")
        raise PaymentNotConfirmed()
    user = session.get(User, payment.user_id)
    if user is None or user.id is None:
        raise PaymentNotConfirmed()
    if payment.status == PaymentStatus.paid:
        session.commit()  # release the row lock
        return PaymentResult(user.id, user.email, payment.amount_kobo // 100, newly_paid=False)

    try:
        verified = gateway.verify(reference)
    except GatewayError as error:
        session.rollback()
        logger.error("verify failed reference=%s error=%s", reference, error)
        raise PaymentNotConfirmed() from error

    if not _is_good(verified.status, verified.amount_kobo, verified.currency, payment):
        if verified.status == "failed":
            payment.status = PaymentStatus.failed
            session.add(payment)
        session.commit()
        logger.info("payment not confirmed reference=%s status=%s", reference, verified.status)
        raise PaymentNotConfirmed()

    payment.status = PaymentStatus.paid
    payment.paid_at = now
    if user.paid_at is None:
        user.paid_at = now
    session.add(payment)
    session.add(user)
    amount_naira = payment.amount_kobo // 100
    record_event(session, user.id, EventType.paid, {"amount_naira": amount_naira}, at=now)
    session.commit()
    logger.info("payment confirmed user_id=%s reference=%s", user.id, reference)
    return PaymentResult(user.id, user.email, amount_naira, newly_paid=True)


def _is_good(status: str, amount_kobo: int, currency: str, payment: Payment) -> bool:
    return status == "success" and amount_kobo >= payment.amount_kobo and currency == CURRENCY
