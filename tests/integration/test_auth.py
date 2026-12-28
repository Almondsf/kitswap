from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import Session, col, select

from app.domain.errors import (
    InvalidEmail,
    InvalidResetLink,
    LoginFailed,
    LoginLocked,
    NotLoggedIn,
    WeakPassword,
)
from app.domain.kit import Item
from app.models import Event, EventType
from app.services.auth import (
    MAX_FAILED_LOGINS,
    MAX_RESET_EMAILS_PER_HOUR,
    SESSION_LIFETIME,
    check_reset_token,
    login,
    logout,
    request_password_reset,
    reset_password,
    user_id_for_session,
)
from app.services.signup import JoinRequest, join
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)
EMAIL = "ada@example.com"
PASSWORD = "camp kit 2026"


def signed_up(session: Session, ids: tuple[int, int]) -> int:
    camp_id, cohort_id = ids
    request = JoinRequest(phone="08031234567", email=EMAIL, password=PASSWORD, camp_id=camp_id,
                          cohort_id=cohort_id, sizes={Item.jungle_boots: 4})  # fmt: skip
    return join(session, request, NOW).user_id


def event_types(session: Session) -> list[EventType]:
    return [event.type for event in session.exec(select(Event).order_by(col(Event.id))).all()]


def reset_token_from(body: str) -> str:
    marker = "/reset-password?token="
    return body.split(marker, 1)[1].split()[0]


# --- login / logout / sessions ---


def test_login_with_email_and_password(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = signed_up(session, camp_id_and_open_cohort_id)
    result = login(session, " ADA@example.com ", PASSWORD, NOW)
    assert result.user_id == user_id
    assert user_id_for_session(session, result.session_token, NOW) == user_id
    assert event_types(session)[-1] == EventType.login


def test_wrong_password_and_unknown_email_fail_the_same_way(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    with pytest.raises(LoginFailed) as wrong_password:
        login(session, EMAIL, "not the password", NOW)
    with pytest.raises(LoginFailed) as unknown_email:
        login(session, "nobody@example.com", PASSWORD, NOW)
    assert wrong_password.value.message == unknown_email.value.message
    assert event_types(session)[-2:] == [EventType.login_failed, EventType.login_failed]


def test_login_locks_after_repeated_failures(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    for _ in range(MAX_FAILED_LOGINS):
        with pytest.raises(LoginFailed):
            login(session, EMAIL, "wrong password!", NOW)
    with pytest.raises(LoginLocked):
        login(session, EMAIL, PASSWORD, NOW)  # even the right password, while locked
    # The lock expires.
    later = NOW + timedelta(minutes=16)
    assert login(session, EMAIL, PASSWORD, later).user_id


def test_logout_ends_only_that_session(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    phone = login(session, EMAIL, PASSWORD, NOW)
    laptop = login(session, EMAIL, PASSWORD, NOW)
    logout(session, phone.session_token)
    with pytest.raises(NotLoggedIn):
        user_id_for_session(session, phone.session_token, NOW)
    assert user_id_for_session(session, laptop.session_token, NOW) == laptop.user_id


def test_sessions_expire(session: Session, camp_id_and_open_cohort_id: tuple[int, int]) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    result = login(session, EMAIL, PASSWORD, NOW)
    with pytest.raises(NotLoggedIn):
        user_id_for_session(
            session, result.session_token, NOW + SESSION_LIFETIME + timedelta(seconds=1)
        )


def test_unknown_session_token_is_not_logged_in(session: Session) -> None:
    with pytest.raises(NotLoggedIn):
        user_id_for_session(session, "not-a-real-token", NOW)


def test_user_page_shows_the_users_kits(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = signed_up(session, camp_id_and_open_cohort_id)
    page = get_user_page(session, user_id, NOW.date())
    assert page.camp_name == "Testland"
    assert [(row.item, row.actual_label) for row in page.kits] == [(Item.jungle_boots, "39")]


# --- password reset ---


def test_reset_email_is_sent_only_for_known_accounts(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    email = request_password_reset(session, "Ada@Example.com", NOW)
    assert email is not None
    assert email.to == EMAIL
    assert "/reset-password?token=" in email.body
    assert request_password_reset(session, "nobody@example.com", NOW) is None
    assert event_types(session)[-1] == EventType.password_reset_requested


def test_malformed_email_is_rejected(session: Session) -> None:
    with pytest.raises(InvalidEmail):
        request_password_reset(session, "nope", NOW)


def test_reset_sets_new_password_logs_in_and_ends_other_sessions(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    stolen = login(session, EMAIL, PASSWORD, NOW)
    email = request_password_reset(session, EMAIL, NOW)
    assert email is not None
    token = reset_token_from(email.body)

    check_reset_token(session, token, NOW)
    result = reset_password(session, token, "a brand new password", NOW)

    assert user_id_for_session(session, result.session_token, NOW) == result.user_id
    with pytest.raises(NotLoggedIn):
        user_id_for_session(session, stolen.session_token, NOW)
    with pytest.raises(LoginFailed):
        login(session, EMAIL, PASSWORD, NOW)
    assert login(session, EMAIL, "a brand new password", NOW).user_id == result.user_id
    assert EventType.password_reset in event_types(session)


def test_reset_link_works_once(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    email = request_password_reset(session, EMAIL, NOW)
    assert email is not None
    token = reset_token_from(email.body)
    reset_password(session, token, "a brand new password", NOW)
    with pytest.raises(InvalidResetLink):
        reset_password(session, token, "another new password", NOW)


def test_reset_link_expires(session: Session, camp_id_and_open_cohort_id: tuple[int, int]) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    email = request_password_reset(session, EMAIL, NOW)
    assert email is not None
    with pytest.raises(InvalidResetLink):
        check_reset_token(
            session, reset_token_from(email.body), NOW + timedelta(hours=1, seconds=1)
        )


def test_new_reset_link_cancels_older_ones(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    first = request_password_reset(session, EMAIL, NOW)
    second = request_password_reset(session, EMAIL, NOW)
    assert first is not None and second is not None
    with pytest.raises(InvalidResetLink):
        check_reset_token(session, reset_token_from(first.body), NOW)
    check_reset_token(session, reset_token_from(second.body), NOW)


def test_weak_new_password_is_rejected_and_link_stays_usable(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    email = request_password_reset(session, EMAIL, NOW)
    assert email is not None
    token = reset_token_from(email.body)
    with pytest.raises(WeakPassword):
        reset_password(session, token, "short", NOW)
    check_reset_token(session, token, NOW)


def test_reset_emails_are_capped_per_hour(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    sent = [
        request_password_reset(session, EMAIL, NOW) for _ in range(MAX_RESET_EMAILS_PER_HOUR + 2)
    ]
    assert sum(email is not None for email in sent) == MAX_RESET_EMAILS_PER_HOUR


def test_garbage_reset_token_is_invalid(session: Session) -> None:
    with pytest.raises(InvalidResetLink):
        check_reset_token(session, "garbage", NOW)
