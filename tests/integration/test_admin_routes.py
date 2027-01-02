"""The admin pages over HTTP: login, guard, dashboard and each editable thing."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlmodel import Session, select

from app.config import get_settings
from app.db import get_session
from app.main import create_app
from app.models import Camp, Cohort, User
from app.rate_limit import limiter
from app.services.site_settings import get_site_settings

pytestmark = pytest.mark.integration

BASE = "https://testserver"
ORIGIN = {"origin": BASE}
ADMIN_PASSWORD = "a-long-admin-password"


def build(session: Session, **overrides: object) -> TestClient:
    settings = get_settings().model_copy(update=overrides)
    app = create_app(settings)
    app.dependency_overrides[get_session] = lambda: session
    return TestClient(app, base_url=BASE, follow_redirects=False)


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    limiter.reset()
    with build(
        session,
        admin_password=SecretStr(ADMIN_PASSWORD),
        paystack_secret_key=SecretStr("sk_test_x"),
    ) as test_client:
        yield test_client
    limiter.reset()


def log_in(client: TestClient) -> None:
    response = client.post("/admin/login", data={"password": ADMIN_PASSWORD}, headers=ORIGIN)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"


def test_admin_does_not_exist_without_a_password(session: Session) -> None:
    with build(session, admin_password=None) as no_admin:
        assert no_admin.get("/admin").status_code == 404
        assert no_admin.get("/admin/login").status_code == 404


def test_admin_pages_require_login(client: TestClient) -> None:
    for path in ("/admin", "/admin/settings", "/admin/batches", "/admin/camps",
                 "/admin/reports", "/admin/payments"):  # fmt: skip
        response = client.get(path)
        assert response.status_code == 303, path
        assert response.headers["location"] == "/admin/login"


def test_wrong_password_is_refused_and_right_one_sets_a_strict_cookie(client: TestClient) -> None:
    wrong = client.post("/admin/login", data={"password": "nope"}, headers=ORIGIN)
    assert wrong.status_code == 400
    assert "set-cookie" not in wrong.headers

    right = client.post("/admin/login", data={"password": ADMIN_PASSWORD}, headers=ORIGIN)
    cookie = right.headers["set-cookie"].lower()
    for flag in ("kitswap_admin=", "httponly", "secure", "samesite=strict", "path=/admin"):
        assert flag in cookie
    assert client.get("/admin").status_code == 200


def test_admin_login_is_rate_limited(client: TestClient) -> None:
    statuses = [
        client.post("/admin/login", data={"password": "wrong"}, headers=ORIGIN).status_code
        for _ in range(8)
    ]
    assert 429 in statuses


def test_logout_ends_the_admin_session(client: TestClient) -> None:
    log_in(client)
    client.post("/admin/logout", headers=ORIGIN)
    assert client.get("/admin").status_code == 303


def test_dashboard_shows_the_numbers(client: TestClient) -> None:
    log_in(client)
    page = client.get("/admin").text
    for label in ("Users", "Paid", "Revenue", "Swaps", "Chats opened"):
        assert label in page
    assert '<meta name="robots" content="noindex, nofollow">' in page


def test_payments_can_be_switched_on_and_repriced(client: TestClient, session: Session) -> None:
    log_in(client)
    response = client.post(
        "/admin/settings", data={"payments_enabled": "on", "price_naira": "400"}, headers=ORIGIN
    )
    assert response.status_code == 303
    settings = get_site_settings(session)
    assert (settings.payments_enabled, settings.match_price_naira) == (True, 400)

    client.post("/admin/settings", data={"price_naira": "400"}, headers=ORIGIN)  # unticked = off
    assert get_site_settings(session).payments_enabled is False


def test_payments_cannot_be_switched_on_without_paystack(session: Session) -> None:
    limiter.reset()
    with build(session, admin_password=SecretStr(ADMIN_PASSWORD), paystack_secret_key=None) as c:
        log_in(c)
        response = c.post(
            "/admin/settings", data={"payments_enabled": "on", "price_naira": "300"}, headers=ORIGIN
        )
        assert response.status_code == 400
        assert "PAYSTACK_SECRET_KEY" in response.text
    assert get_site_settings(session).payments_enabled is False


def test_a_batch_can_be_added(client: TestClient, session: Session) -> None:
    log_in(client)
    form = {"year": "2027", "batch": "B", "stream": "2",
            "camp_starts": "2027-05-10", "camp_ends": "2027-05-31"}  # fmt: skip
    assert client.post("/admin/batches", data=form, headers=ORIGIN).status_code == 303
    assert session.exec(select(Cohort).where(Cohort.name == "2027 Batch B Stream 2")).one()
    assert "2027 Batch B Stream 2" in client.get("/admin/batches").text


def test_a_camp_can_be_renamed(
    client: TestClient, session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, _ = camp_id_and_open_cohort_id
    log_in(client)
    response = client.post(
        f"/admin/camps/{camp_id}", data={"name": "Testland Camp"}, headers=ORIGIN
    )
    assert response.status_code == 303
    camp = session.get(Camp, camp_id)
    assert camp is not None and camp.name == "Testland Camp"


def test_payment_lookup_and_mark_paid(
    client: TestClient, session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    from datetime import UTC, datetime

    from app.domain.kit import Item
    from app.services.signup import JoinRequest, join

    ids = camp_id_and_open_cohort_id
    request = JoinRequest(phone="0803 999 0000", email="help.me@example.com",
                          password="camp kit 2026", camp_id=ids[0], cohort_id=ids[1],
                          sizes={Item.jungle_boots: 4})  # fmt: skip
    user_id = join(session, request, datetime.now(UTC)).user_id

    log_in(client)
    page = client.get("/admin/payments?q=help.me@example.com").text
    assert "help.me@example.com" in page
    assert "+2348039990000" not in page and "08039990000" not in page  # never phones

    response = client.post(f"/admin/payments/{user_id}/mark-paid", headers=ORIGIN)
    assert response.status_code == 303
    user = session.get(User, user_id)
    assert user is not None and user.paid_at is not None


def test_admin_forms_reject_other_websites(client: TestClient) -> None:
    log_in(client)
    response = client.post(
        "/admin/settings",
        data={"payments_enabled": "on", "price_naira": "300"},
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_robots_keeps_admin_out(client: TestClient) -> None:
    assert (
        "/admin" in client.get("/robots.txt").text
        or "Disallow: /" in client.get("/robots.txt").text
    )
