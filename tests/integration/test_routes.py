"""End-to-end HTTP tests of the plain (no-JavaScript) form flows."""

import gzip
import html
import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session

from app.db import get_session
from app.main import create_app
from app.rate_limit import limiter

pytestmark = pytest.mark.integration

ORIGIN = {"origin": "http://testserver"}
PAGE_BUDGET_BYTES = 30 * 1024


@pytest.fixture
def client(session: Session) -> Iterator[TestClient]:
    app = create_app()
    app.dependency_overrides[get_session] = lambda: session
    limiter.reset()
    with TestClient(app, follow_redirects=False) as test_client:
        yield test_client
    limiter.reset()


def join_form(camp_id: int, cohort_id: int, **overrides: str) -> dict[str, str]:
    form = {
        "phone": "0803 123 4567",
        "camp_id": str(camp_id),
        "cohort_id": str(cohort_id),
        "size_jungle_boots": "4",
        "size_khaki_jacket": "",  # skipped
    }
    form.update(overrides)
    return form


def sign_up(client: TestClient, ids: tuple[int, int]) -> str:
    response = client.post("/join", data=join_form(*ids), headers=ORIGIN)
    assert response.status_code == 303
    match = re.fullmatch(r"/u/([A-Za-z0-9_-]+)\?welcome=1", response.headers["location"])
    assert match is not None
    return match.group(1)


def test_home_without_cookie_goes_to_join(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 303
    assert response.headers["location"] == "/join"


def test_join_page_lists_options_and_works_without_js(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    response = client.get("/join")
    assert response.status_code == 200
    html = response.text
    assert '<form method="post" action="/join"' in html
    assert "Testland" in html and "Open Test Cohort" in html
    assert 'name="size_jungle_boots"' in html
    assert response.headers["referrer-policy"] == "same-origin"


def test_join_redirects_to_user_page_and_sets_secure_cookie(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    response = client.post("/join", data=join_form(*camp_id_and_open_cohort_id), headers=ORIGIN)
    assert response.status_code == 303
    cookie = response.headers["set-cookie"].lower()
    for flag in ("httponly", "secure", "samesite=lax", "max-age="):
        assert flag in cookie

    page = client.get(response.headers["location"])
    assert page.status_code == 200
    assert "Jungle boots" in page.text
    assert "Khaki jacket" not in page.text  # skipped item has no row
    assert "Create my recovery code" in page.text


def test_join_errors_rerender_next_to_the_field_and_keep_input(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    form = join_form(*camp_id_and_open_cohort_id, phone="12345")
    response = client.post("/join", data=form, headers=ORIGIN)
    assert response.status_code == 400
    assert "Enter a valid phone number" in response.text
    assert 'aria-invalid="true"' in response.text
    assert 'value="12345"' in response.text  # what they typed is kept for correction


def test_join_with_every_item_skipped_explains_why(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    form = join_form(*camp_id_and_open_cohort_id, size_jungle_boots="")
    response = client.post("/join", data=form, headers=ORIGIN)
    assert response.status_code == 400
    assert "at least one item" in response.text


def test_duplicate_join_is_rejected_without_revealing_the_account(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    response = client.post("/join", data=join_form(*camp_id_and_open_cohort_id), headers=ORIGIN)
    assert response.status_code == 400
    assert "already signed up" in response.text
    assert "set-cookie" not in response.headers
    assert "/u/" not in response.text


def test_cross_origin_post_is_blocked(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    response = client.post(
        "/join",
        data=join_form(*camp_id_and_open_cohort_id),
        headers={"origin": "https://evil.example"},
    )
    assert response.status_code == 403


def test_unknown_token_page_is_404_and_clears_cookie(client: TestClient) -> None:
    response = client.get("/u/not-a-real-token")
    assert response.status_code == 404
    assert "set-cookie" in response.headers  # deletes the stale cookie
    assert "Lost your link?" in response.text


def test_recovery_code_flow_end_to_end(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    old_token = sign_up(client, camp_id_and_open_cohort_id)

    shown = client.post(f"/u/{old_token}/recovery-code", headers=ORIGIN)
    assert shown.status_code == 200
    assert shown.headers["cache-control"] == "no-store"
    code_match = re.search(r"KS-[A-Z2-9]{4}-[A-Z2-9]{4}", shown.text)
    assert code_match is not None
    assert "https://wa.me/?text=" in shown.text

    recovered = client.post(
        "/recover", data={"phone": "+2348031234567", "code": code_match.group(0)}, headers=ORIGIN
    )
    assert recovered.status_code == 303
    assert "set-cookie" in recovered.headers
    new_page = client.get(recovered.headers["location"])
    assert new_page.status_code == 200
    assert client.get(f"/u/{old_token}").status_code == 404


def test_wrong_recovery_code_shows_a_generic_error(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    sign_up(client, camp_id_and_open_cohort_id)
    response = client.post(
        "/recover", data={"phone": "08031234567", "code": "KS-2345-6789"}, headers=ORIGIN
    )
    assert response.status_code == 400
    assert "don't match" in html.unescape(response.text)
    assert "KS-2345-6789" not in response.text  # the code is never echoed back


def test_join_is_rate_limited(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    statuses = [
        client.post(
            "/join", data=join_form(*camp_id_and_open_cohort_id, phone="1"), headers=ORIGIN
        ).status_code
        for _ in range(25)
    ]
    assert 429 in statuses
    assert statuses[0] == 400


@pytest.mark.parametrize("path", ["/join", "/recover"])
def test_pages_fit_the_size_budget(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int], path: str
) -> None:
    html = client.get(path).content
    css = client.get("/static/app.css").content
    assert len(gzip.compress(html)) + len(gzip.compress(css)) < PAGE_BUDGET_BYTES


def test_user_page_fits_the_size_budget(
    client: TestClient, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = sign_up(client, camp_id_and_open_cohort_id)
    html = client.get(f"/u/{token}").content
    assert len(gzip.compress(html)) < PAGE_BUDGET_BYTES
