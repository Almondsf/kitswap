"""The in-camp flow over HTTP, as two real users, with plain forms (no JavaScript)."""

import gzip
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.main import create_app
from app.rate_limit import limiter

pytestmark = pytest.mark.integration

BASE = "https://testserver"
ORIGIN = {"origin": BASE}
PASSWORD = "camp kit 2026"
BOOTS = "jungle_boots"
# Boots labels are EU "35".."48"; ordinal 4 = EU 39, ordinal 6 = EU 41.
SIZE_42, SIZE_44 = "4", "6"


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    limiter.reset()
    with TestClient(app, base_url=BASE, follow_redirects=False) as test_client:
        yield test_client
    limiter.reset()


def sign_up(client: TestClient, ids: tuple[int, int], email: str, phone: str, wears: str) -> None:
    client.cookies.clear()
    form = {
        "phone": phone,
        "email": email,
        "password": PASSWORD,
        "camp_id": str(ids[0]),
        "cohort_id": str(ids[1]),
        f"size_{BOOTS}": wears,
    }
    assert client.post("/join", data=form, headers=ORIGIN).status_code == 303


def log_in_as(client: TestClient, email: str) -> None:
    client.cookies.clear()
    response = client.post("/login", data={"email": email, "password": PASSWORD}, headers=ORIGIN)
    assert response.status_code == 303


def given(client: TestClient, size: str) -> None:
    response = client.post(
        f"/me/kits/{BOOTS}/received", data={"received_size": size}, headers=ORIGIN
    )
    assert response.status_code == 303
    # Back to the same card, not the top of the page.
    assert response.headers["location"] == f"/me#kit-{BOOTS}"


def two_matching_members(client: TestClient, ids: tuple[int, int]) -> None:
    """Ada wears 42 but got 44; Bola wears 44 but got 42. Ends logged in as Ada."""
    sign_up(client, ids, "bola@example.com", "0809 111 2222", wears=SIZE_44)
    given(client, SIZE_42)
    sign_up(client, ids, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    given(client, SIZE_44)


def match_kit_id(page_html: str) -> str:
    found = re.search(r'href="/me/contact/(\d+)"', page_html)
    assert found is not None, "no match shown"
    return found.group(1)


def test_entering_the_given_size_and_it_fits(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    page = client.get("/me").text
    assert f'action="/me/kits/{BOOTS}/received"' in page
    assert "It fits" in page

    response = client.post(f"/me/kits/{BOOTS}/fits", headers=ORIGIN)
    assert response.status_code == 303
    assert "Nothing to swap" in client.get("/me").text


def test_a_wrong_size_with_no_match_says_so(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    given(client, SIZE_44)
    page = client.get("/me").text
    assert "People you can swap with" in page
    assert "No match yet" in page


def test_matches_show_sizes_but_never_the_phone_number(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    page = client.get("/me").text
    assert "Exact match" in page
    assert "Chat on WhatsApp" in page
    for fragment in ("8091112222", "2348091112222", "0809"):
        assert fragment not in page


def test_whatsapp_button_redirects_to_the_match(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    kit_id = match_kit_id(client.get("/me").text)
    response = client.get(f"/me/contact/{kit_id}")
    assert response.status_code == 303
    assert response.headers["location"].startswith("https://wa.me/2348091112222?text=")


def test_whatsapp_button_refuses_a_non_match(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    response = client.get("/me/contact/999999")
    assert response.status_code == 400
    assert "isn&#39;t available any more" in response.text
    assert "wa.me" not in response.headers.get("location", "")


def test_swap_closes_both_sides_and_the_other_person_can_reopen(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    kit_id = match_kit_id(client.get("/me").text)

    swapped = client.post(
        f"/me/kits/{BOOTS}/swapped", data={"their_kit_id": kit_id}, headers=ORIGIN
    )
    assert swapped.status_code == 303
    assert "Swapped" in client.get("/me").text

    log_in_as(client, "bola@example.com")
    bola_page = client.get("/me").text
    assert "Swapped" in bola_page
    assert "Reopen" in bola_page

    reopened = client.post(f"/me/kits/{BOOTS}/reopen", headers=ORIGIN)
    assert reopened.status_code == 303
    assert "Chat on WhatsApp" in client.get("/me").text  # matched with Ada again


def test_adding_a_skipped_item(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    assert "Add an item" in client.get("/me").text
    response = client.post(
        "/me/kits",
        data={"item": "khaki_jacket", "actual_size": "2", "received_size": ""},
        headers=ORIGIN,
    )
    assert response.status_code == 303
    page = client.get("/me").text
    assert 'id="kit-khaki_jacket"' in page


def test_invalid_size_rerenders_with_an_error(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    response = client.post(
        f"/me/kits/{BOOTS}/received", data={"received_size": "nope"}, headers=ORIGIN
    )
    assert response.status_code == 400
    assert "isn&#39;t valid" in response.text


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("post", f"/me/kits/{BOOTS}/received"),
        ("post", f"/me/kits/{BOOTS}/fits"),
        ("post", f"/me/kits/{BOOTS}/swapped"),
        ("post", f"/me/kits/{BOOTS}/reopen"),
        ("get", "/me/contact/1"),
    ],
)
def test_actions_require_login(client: TestClient, method: str, path: str) -> None:
    response = client.request(method, path, headers=ORIGIN)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_page_with_matches_fits_the_size_budget(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    assert len(gzip.compress(client.get("/me").content)) < 30 * 1024


@pytest.mark.parametrize(
    ("path", "data"),
    [
        (f"/me/kits/{BOOTS}/fits", {}),
        ("/me/kits", {"item": "khaki_jacket", "actual_size": "2", "received_size": ""}),
    ],
)
def test_actions_jump_back_to_the_item_they_changed(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], path: str, data: dict[str, str]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id, "ada@example.com", "0803 123 4567", wears=SIZE_42)
    response = client.post(path, data=data, headers=ORIGIN)
    item = data.get("item", BOOTS)
    assert response.headers["location"] == f"/me#kit-{item}"
    assert f'id="kit-{item}"' in client.get("/me").text  # the anchor exists on the page


def test_swap_and_reopen_jump_back_to_the_item(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    kit_id = match_kit_id(client.get("/me").text)
    swapped = client.post(
        f"/me/kits/{BOOTS}/swapped", data={"their_kit_id": kit_id}, headers=ORIGIN
    )
    assert swapped.headers["location"] == f"/me#kit-{BOOTS}"
    reopened = client.post(f"/me/kits/{BOOTS}/reopen", headers=ORIGIN)
    assert reopened.headers["location"] == f"/me#kit-{BOOTS}"


def test_reporting_a_match_from_the_page(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    two_matching_members(client, camp_id_and_open_cohort_id)
    page = client.get("/me").text
    assert f'action="/me/kits/{BOOTS}/report"' in page
    kit_id = match_kit_id(page)

    response = client.post(
        f"/me/kits/{BOOTS}/report",
        data={"their_kit_id": kit_id, "reason": "wrong_number"},
        headers=ORIGIN,
    )
    assert response.status_code == 303
    assert response.headers["location"] == f"/me#kit-{BOOTS}"
    assert "Chat on WhatsApp" not in client.get("/me").text  # match is gone for the reporter

    log_in_as(client, "bola@example.com")
    assert "Chat on WhatsApp" not in client.get("/me").text  # and the reporter is gone for them


def test_daily_contact_limit_message_is_shown(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import matches

    monkeypatch.setattr(matches, "CONTACTS_PER_DAY", 0)
    two_matching_members(client, camp_id_and_open_cohort_id)
    kit_id = match_kit_id(client.get("/me").text)
    response = client.get(f"/me/contact/{kit_id}")
    assert response.status_code == 400
    assert "daily limit" in response.text
