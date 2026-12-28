"""End-to-end HTTP tests of the plain (no-JavaScript) form flows."""

import gzip
import html
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.mail import OutgoingEmail, get_mailer
from app.main import create_app
from app.rate_limit import limiter
from app.web import COOKIE_NAME

pytestmark = pytest.mark.integration

BASE = "https://testserver"  # https so the Secure session cookie is sent back
ORIGIN = {"origin": BASE}
PAGE_BUDGET_BYTES = 30 * 1024
EMAIL = "ada@example.com"
PASSWORD = "camp kit 2026"


class FakeMailer:
    def __init__(self) -> None:
        self.sent: list[OutgoingEmail] = []

    def send(self, email: OutgoingEmail) -> None:
        self.sent.append(email)


@pytest.fixture
def mailer() -> FakeMailer:
    return FakeMailer()


@pytest.fixture
def client(session: Session, mailer: FakeMailer) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_mailer] = lambda: mailer
    limiter.reset()
    with TestClient(app, base_url=BASE, follow_redirects=False) as test_client:
        yield test_client
    limiter.reset()


def join_form(ids: tuple[int, int], **overrides: str) -> dict[str, str]:
    form = {
        "phone": "0803 123 4567",
        "email": EMAIL,
        "password": PASSWORD,
        "camp_id": str(ids[0]),
        "cohort_id": str(ids[1]),
        "size_jungle_boots": "4",
        "size_khaki_jacket": "",  # skipped
    }
    form.update(overrides)
    return form


def sign_up(client: TestClient, ids: tuple[int, int]) -> None:
    response = client.post("/join", data=join_form(ids), headers=ORIGIN)
    assert response.status_code == 303
    assert response.headers["location"] == "/me?welcome=1"


def text_of(response_text: str) -> str:
    return html.unescape(response_text)


# --- signup ---


def test_home_welcomes_visitors_and_sends_members_to_their_page(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    welcome = client.get("/")
    assert welcome.status_code == 200
    assert 'href="/join"' in welcome.text
    assert "How it works" in welcome.text
    sign_up(client, camp_id_and_open_cohort_id)
    assert client.get("/").headers["location"] == "/me"


def test_join_page_works_without_js(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    response = client.get("/join")
    assert response.status_code == 200
    page = response.text
    assert '<form method="post" action="/join"' in page
    for field in ('name="email"', 'name="password"', 'name="phone"', 'name="size_jungle_boots"'):
        assert field in page
    assert "Testland" in page and "Open Test Cohort" in page
    assert response.headers["referrer-policy"] == "same-origin"


def test_join_logs_in_with_a_secure_session_cookie(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    response = client.post("/join", data=join_form(camp_id_and_open_cohort_id), headers=ORIGIN)
    assert response.status_code == 303
    cookie = response.headers["set-cookie"].lower()
    assert cookie.startswith(f"{COOKIE_NAME}=")
    for flag in ("httponly", "secure", "samesite=lax", "max-age="):
        assert flag in cookie

    page = client.get("/me")
    assert page.status_code == 200
    assert page.headers["cache-control"] == "no-store"
    assert "Jungle boots" in page.text
    assert 'id="kit-khaki_jacket"' not in page.text  # skipped item has no kit card


def test_join_errors_rerender_with_input_kept_but_never_the_password(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    form = join_form(camp_id_and_open_cohort_id, phone="12345")
    response = client.post("/join", data=form, headers=ORIGIN)
    assert response.status_code == 400
    assert "Enter a valid phone number" in response.text
    assert 'aria-invalid="true"' in response.text
    assert 'value="12345"' in response.text
    assert f'value="{EMAIL}"' in response.text
    assert PASSWORD not in response.text


def test_duplicate_email_is_rejected(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    client.cookies.clear()
    form = join_form(camp_id_and_open_cohort_id, phone="0809 999 9999")
    response = client.post("/join", data=form, headers=ORIGIN)
    assert response.status_code == 400
    assert "already has an account" in text_of(response.text)
    assert "set-cookie" not in response.headers


def test_cross_origin_post_is_blocked(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    form = join_form(camp_id_and_open_cohort_id)
    response = client.post("/join", data=form, headers={"origin": "https://evil.example"})
    assert response.status_code == 403


# --- login / logout ---


def test_me_requires_login(client: TestClient) -> None:
    response = client.get("/me")
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_logout_then_login_again(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    logged_out = client.post("/logout", headers=ORIGIN)
    assert logged_out.status_code == 303
    assert client.get("/me").status_code == 303

    assert client.get("/login").status_code == 200
    logged_in = client.post(
        "/login", data={"email": "ADA@example.com", "password": PASSWORD}, headers=ORIGIN
    )
    assert logged_in.status_code == 303
    assert logged_in.headers["location"] == "/me"
    assert client.get("/me").status_code == 200


def test_wrong_password_shows_a_generic_error(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    client.post("/logout", headers=ORIGIN)
    response = client.post(
        "/login", data={"email": EMAIL, "password": "not the password"}, headers=ORIGIN
    )
    assert response.status_code == 400
    assert "don't match" in text_of(response.text)
    assert f'value="{EMAIL}"' in response.text
    assert "not the password" not in response.text


def test_login_is_rate_limited(client: TestClient) -> None:
    statuses = [
        client.post(
            "/login", data={"email": "x@example.com", "password": "nope nope"}, headers=ORIGIN
        ).status_code
        for _ in range(25)
    ]
    assert statuses[0] == 400
    assert 429 in statuses


# --- password reset ---


def test_forgot_password_looks_the_same_for_known_and_unknown_emails(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], mailer: FakeMailer
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    known = client.post("/forgot-password", data={"email": EMAIL}, headers=ORIGIN)
    unknown = client.post("/forgot-password", data={"email": "nobody@example.com"}, headers=ORIGIN)
    assert known.status_code == unknown.status_code == 303
    assert known.headers["location"] == unknown.headers["location"]
    assert [email.to for email in mailer.sent] == [EMAIL]
    page = client.get(known.headers["location"])
    assert "If that email has an account" in text_of(page.text)


def test_full_password_reset_flow(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], mailer: FakeMailer
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    client.post("/logout", headers=ORIGIN)
    client.post("/forgot-password", data={"email": EMAIL}, headers=ORIGIN)
    match = re.search(
        r"https?://[^/\s]+(/reset-password\?token=[A-Za-z0-9_-]+)", mailer.sent[0].body
    )
    assert match is not None
    link = match.group(1)
    token = link.split("token=", 1)[1]

    form_page = client.get(link)
    assert form_page.status_code == 200
    assert form_page.headers["cache-control"] == "no-store"
    assert 'name="token"' in form_page.text

    weak = client.post(
        "/reset-password", data={"token": token, "password": "short"}, headers=ORIGIN
    )
    assert weak.status_code == 400
    assert "at least 8 characters" in weak.text

    done = client.post(
        "/reset-password", data={"token": token, "password": "a brand new password"}, headers=ORIGIN
    )
    assert done.status_code == 303
    assert client.get("/me").status_code == 200  # logged in by the reset

    reused = client.get(link)
    assert reused.status_code == 400
    assert "expired or was already used" in reused.text


def test_garbage_reset_link_explains_itself(client: TestClient) -> None:
    response = client.get("/reset-password?token=garbage")
    assert response.status_code == 400
    assert "Request a new one" in response.text


# --- budget ---


@pytest.mark.parametrize("path", ["/join", "/login", "/forgot-password"])
def test_pages_fit_the_size_budget(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], path: str
) -> None:
    page = client.get(path).content
    css = client.get("/static/app.css").content
    assert len(gzip.compress(page)) + len(gzip.compress(css)) < PAGE_BUDGET_BYTES


def test_user_page_fits_the_size_budget(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    assert len(gzip.compress(client.get("/me").content)) < PAGE_BUDGET_BYTES
