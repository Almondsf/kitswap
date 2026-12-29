"""The payment flow over HTTP with a fake Paystack: pay, return, webhook, receipts."""

import hashlib
import hmac
import json
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.mail import OutgoingEmail, get_mailer
from app.main import create_app
from app.models import Payment, PaymentStatus, User
from app.paystack import get_gateway
from app.rate_limit import limiter
from app.services.site_settings import get_site_settings
from tests.integration.test_billing import FakeGateway

pytestmark = pytest.mark.integration

BASE = "https://testserver"
ORIGIN = {"origin": BASE}
SECRET = "sk_test_webhook_secret"
BOOTS = "jungle_boots"


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []

    def send(self, email: OutgoingEmail) -> None:
        self.sent.append(email)


@pytest.fixture
def gateway() -> FakeGateway:
    return FakeGateway()


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def client(session: Session, gateway: FakeGateway, mailer: FakeMailer) -> Iterator[TestClient]:
    settings = get_settings().model_copy(
        update={"paystack_secret_key": get_settings().secret_key.__class__(SECRET)}
    )
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_gateway] = lambda: gateway
    app.dependency_overrides[get_mailer] = lambda: mailer
    app.dependency_overrides[get_settings] = lambda: settings
    limiter.reset()
    with TestClient(app, base_url=BASE, follow_redirects=False) as test_client:
        yield test_client
    limiter.reset()


@pytest.fixture
def payments_on(session: Session) -> None:
    get_site_settings(session).payments_enabled = True
    session.flush()


def sign_up(client: TestClient, ids: tuple[int, int], email: str, phone: str, wears: str) -> None:
    client.cookies.clear()
    form = {"phone": phone, "email": email, "password": "camp kit 2026",
            "camp_id": str(ids[0]), "cohort_id": str(ids[1]), f"size_{BOOTS}": wears}  # fmt: skip
    assert client.post("/join", data=form, headers=ORIGIN).status_code == 303


def given(client: TestClient, size: str) -> None:
    client.post(f"/me/kits/{BOOTS}/received", data={"received_size": size}, headers=ORIGIN)


def pay(client: TestClient, gateway: FakeGateway) -> str:
    """Start checkout and come back from Paystack; returns the reference."""
    start = client.post("/me/pay", headers=ORIGIN)
    assert start.status_code == 303
    reference = str(gateway.started[-1]["reference"])
    assert start.headers["location"] == f"https://checkout.paystack.test/{reference}"
    back = client.get(f"/me/pay/callback?trxref={reference}&reference={reference}")
    assert back.status_code == 303
    assert back.headers["location"] == "/me?paid=1"
    return reference


def webhook(client: TestClient, body: dict[str, object], secret: str = SECRET) -> int:
    raw = json.dumps(body).encode()
    signature = hmac.new(secret.encode(), raw, hashlib.sha512).hexdigest()
    response = client.post(
        "/webhooks/paystack",
        content=raw,
        headers={"x-paystack-signature": signature, "content-type": "application/json"},
    )
    return response.status_code


def test_unpaid_user_sees_the_price_and_how_many_matches_wait(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway,
    payments_on: None,
) -> None:  # fmt: skip
    ids = camp_id_and_open_cohort_id
    sign_up(client, ids, "bola@example.com", "0809 111 2222", wears="6")
    given(client, "4")
    pay(client, gateway)
    sign_up(client, ids, "ada@example.com", "0803 123 4567", wears="4")
    given(client, "6")

    page = client.get("/me").text
    assert "₦300" in page
    assert 'action="/me/pay"' in page
    assert "1 person</strong> can swap" in page
    assert "Chat on WhatsApp" not in page


def test_paying_unlocks_matches_and_sends_a_receipt(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway,
    mailer: FakeMailer, payments_on: None,
) -> None:  # fmt: skip
    ids = camp_id_and_open_cohort_id
    sign_up(client, ids, "bola@example.com", "0809 111 2222", wears="6")
    given(client, "4")
    pay(client, gateway)
    sign_up(client, ids, "ada@example.com", "0803 123 4567", wears="4")
    given(client, "6")
    pay(client, gateway)

    page = client.get("/me?paid=1").text
    assert "Payment received" in page
    assert "Chat on WhatsApp" in page
    assert 'action="/me/pay"' not in page
    assert [email.to for email in mailer.sent] == ["bola@example.com", "ada@example.com"]
    assert "₦300" in mailer.sent[0].body


def test_webhook_confirms_a_payment_when_the_user_never_returned(
    client: TestClient, session: Session, camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway, payments_on: None,
) -> None:  # fmt: skip
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears="4")
    client.post("/me/pay", headers=ORIGIN)  # leaves for Paystack, closes the tab
    reference = str(gateway.started[-1]["reference"])

    status = webhook(client, {"event": "charge.success", "data": {"reference": reference}})

    assert status == 200
    payment = session.exec(select(Payment).where(Payment.reference == reference)).one()
    assert payment.status == PaymentStatus.paid
    assert webhook(client, {"event": "charge.success", "data": {"reference": reference}}) == 200


def test_webhook_with_a_bad_signature_is_rejected(
    client: TestClient, session: Session, camp_id_and_open_cohort_id: tuple[int, int],
    gateway: FakeGateway, payments_on: None,
) -> None:  # fmt: skip
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears="4")
    client.post("/me/pay", headers=ORIGIN)
    reference = str(gateway.started[-1]["reference"])

    body = {"event": "charge.success", "data": {"reference": reference}}
    assert webhook(client, body, secret="sk_test_forged") == 401
    user = session.exec(select(User).where(User.email == "ada@example.com")).one()
    assert user.paid_at is None


def test_webhook_ignores_other_events_and_unknown_references(client: TestClient) -> None:
    assert webhook(client, {"event": "transfer.success", "data": {}}) == 200
    assert webhook(client, {"event": "charge.success", "data": {"reference": "ks_nope"}}) == 200


def test_a_failed_payment_shows_a_friendly_message(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], gateway: FakeGateway,
    payments_on: None,
) -> None:  # fmt: skip
    from app.paystack import VerifiedTransaction

    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears="4")
    client.post("/me/pay", headers=ORIGIN)
    reference = str(gateway.started[-1]["reference"])
    gateway.outcomes[reference] = VerifiedTransaction(reference, "failed", 30000, "NGN")

    back = client.get(f"/me/pay/callback?reference={reference}")
    assert back.status_code == 400
    assert "couldn" in back.text and "confirm" in back.text


def test_with_payments_off_there_is_no_paywall(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears="4")
    assert 'action="/me/pay"' not in client.get("/me").text
    assert not re.search(r"₦\d", client.get("/").text)


def test_home_page_shows_the_price_when_payments_are_on(
    client: TestClient, payments_on: None
) -> None:
    page = client.get("/").text
    assert "₦300" in page
