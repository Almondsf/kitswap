"""One-off ₦300 payment to get matched, with a fake Paystack (no network, no money)."""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from itertools import count

import pytest
from sqlmodel import Session, select

from app.domain.errors import AlreadyPaid, PaymentNotConfirmed, PaymentRequired, PaymentUnavailable
from app.domain.kit import Item
from app.models import Event, EventType, Kit, Payment, PaymentStatus, User
from app.paystack import GatewayError, VerifiedTransaction
from app.services.billing import confirm_payment, start_checkout
from app.services.kits import set_received
from app.services.matches import contact_url
from app.services.signup import JoinRequest, join
from app.services.site_settings import get_site_settings
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
TODAY = NOW.date()
BOOTS = Item.jungle_boots
CALLBACK = "https://kitswap.test/me/pay/callback"
_numbers = count(1)


@dataclass
class FakeGateway:
    """Records checkouts; verify() answers from `outcomes` (default: success)."""

    started: list[dict[str, str | int]] = field(default_factory=list)
    outcomes: dict[str, VerifiedTransaction] = field(default_factory=dict)
    down: bool = False

    def initialize(self, *, email: str, amount_kobo: int, reference: str, callback_url: str) -> str:
        if self.down:
            raise GatewayError("down")
        self.started.append({"email": email, "amount_kobo": amount_kobo,
                             "reference": reference, "callback_url": callback_url})  # fmt: skip
        return f"https://checkout.paystack.test/{reference}"

    def verify(self, reference: str) -> VerifiedTransaction:
        default = VerifiedTransaction(reference, "success", 30000, "NGN")
        return self.outcomes.get(reference, default)


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def payments_on(session: Session) -> Iterator[None]:
    """Switch payments on the way the admin page does: in site_settings."""
    get_site_settings(session).payments_enabled = True
    session.flush()
    yield


def member(session: Session, ids: tuple[int, int], actual: int, received: int) -> int:
    n = next(_numbers)
    request = JoinRequest(phone=f"0805{n:07d}", email=f"pay{n}@example.com",
                          password="camp kit 2026", camp_id=ids[0], cohort_id=ids[1],
                          sizes={BOOTS: actual})  # fmt: skip
    user_id = join(session, request, NOW).user_id
    set_received(session, user_id, BOOTS, received, NOW)
    return user_id


def paid_member(
    session: Session, ids: tuple[int, int], gateway: FakeGateway, actual: int, received: int
) -> int:
    user_id = member(session, ids, actual, received)
    start_checkout(session, user_id, gateway, CALLBACK)
    confirm_payment(session, str(gateway.started[-1]["reference"]), gateway, NOW)
    return user_id


def kit_id(session: Session, user_id: int) -> int:
    kit = session.exec(select(Kit).where(Kit.user_id == user_id, Kit.item == BOOTS)).one()
    assert kit.id is not None
    return kit.id


# --- checkout and confirmation ---


def test_checkout_creates_a_pending_payment_for_300_naira(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 4, 6)
    url = start_checkout(session, user_id, gateway, CALLBACK)

    started = gateway.started[0]
    assert url == f"https://checkout.paystack.test/{started['reference']}"
    assert started["amount_kobo"] == 30000
    assert started["callback_url"] == CALLBACK
    payment = session.exec(select(Payment).where(Payment.user_id == user_id)).one()
    assert (payment.status, payment.amount_kobo, payment.currency) == (
        PaymentStatus.pending,
        30000,
        "NGN",
    )


def test_confirmed_payment_unlocks_once(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 4, 6)
    start_checkout(session, user_id, gateway, CALLBACK)
    reference = str(gateway.started[0]["reference"])

    first = confirm_payment(session, reference, gateway, NOW)
    second = confirm_payment(session, reference, gateway, NOW)  # webhook after callback

    assert first.newly_paid is True and second.newly_paid is False
    user = session.get(User, user_id)
    assert user is not None and user.paid_at is not None
    paid_events = session.exec(select(Event).where(Event.type == EventType.paid)).all()
    assert len(paid_events) == 1
    assert paid_events[0].payload == {"amount_naira": 300}


def test_paying_twice_is_refused(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway
) -> None:
    user_id = paid_member(session, camp_id_and_open_cohort_id, gateway, 4, 6)
    with pytest.raises(AlreadyPaid):
        start_checkout(session, user_id, gateway, CALLBACK)


@pytest.mark.parametrize(
    "outcome",
    [
        VerifiedTransaction("", "failed", 30000, "NGN"),
        VerifiedTransaction("", "abandoned", 30000, "NGN"),
        VerifiedTransaction("", "success", 100, "NGN"),  # underpaid
        VerifiedTransaction("", "success", 30000, "USD"),  # wrong currency
    ],
)
def test_unconfirmed_payments_do_not_unlock(
    session: Session,
    camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway,
    outcome: VerifiedTransaction,
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 4, 6)
    start_checkout(session, user_id, gateway, CALLBACK)
    reference = str(gateway.started[0]["reference"])
    gateway.outcomes[reference] = outcome

    with pytest.raises(PaymentNotConfirmed):
        confirm_payment(session, reference, gateway, NOW)
    user = session.get(User, user_id)
    assert user is not None and user.paid_at is None


def test_unknown_reference_is_not_confirmed(session: Session, gateway: FakeGateway) -> None:
    with pytest.raises(PaymentNotConfirmed):
        confirm_payment(session, "ks_not_ours", gateway, NOW)


def test_paystack_down_shows_a_friendly_error(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 4, 6)
    gateway.down = True
    with pytest.raises(PaymentUnavailable):
        start_checkout(session, user_id, gateway, CALLBACK)


# --- matching only between paid users (when payments are on) ---


def test_unpaid_users_see_how_many_matches_wait_but_not_who(
    session: Session,
    camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway,
    payments_on: None,
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, 4, 6)
    paid_member(session, ids, gateway, 6, 4)
    paid_member(session, ids, gateway, 6, 4)

    page = get_user_page(session, me, TODAY)
    assert page.payment_required is True
    assert page.price_naira == 300
    row = page.kits[0]
    assert row.matches == []
    assert row.locked_match_count == 2


def test_unpaid_users_are_left_out_of_others_matches(
    session: Session,
    camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway,
    payments_on: None,
) -> None:
    ids = camp_id_and_open_cohort_id
    payer = paid_member(session, ids, gateway, 4, 6)
    unpaid = member(session, ids, 6, 4)
    assert get_user_page(session, payer, TODAY).kits[0].matches == []

    start_checkout(session, unpaid, gateway, CALLBACK)
    confirm_payment(session, str(gateway.started[-1]["reference"]), gateway, NOW)
    assert [m.kit_id for m in get_user_page(session, payer, TODAY).kits[0].matches] == [
        kit_id(session, unpaid)
    ]


def test_unpaid_users_cannot_open_chats(
    session: Session,
    camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway,
    payments_on: None,
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, 4, 6)
    them = paid_member(session, ids, gateway, 6, 4)
    with pytest.raises(PaymentRequired):
        contact_url(session, me, kit_id(session, them), TODAY, now=NOW)


def test_with_payments_off_everyone_is_matched(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    me = member(session, ids, 4, 6)
    member(session, ids, 6, 4)
    page = get_user_page(session, me, TODAY)
    assert page.payment_required is False
    assert len(page.kits[0].matches) == 1


def test_price_comes_from_site_settings(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway
) -> None:
    get_site_settings(session).match_price_naira = 500
    session.flush()
    user_id = member(session, camp_id_and_open_cohort_id, 4, 6)
    start_checkout(session, user_id, gateway, CALLBACK)
    assert gateway.started[0]["amount_kobo"] == 50000


def test_payments_default_to_off_at_300_naira(session: Session) -> None:
    settings = get_site_settings(session)
    assert (settings.payments_enabled, settings.match_price_naira) == (False, 300)
