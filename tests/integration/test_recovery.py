from datetime import UTC, datetime

import pytest
from sqlmodel import Session, col, select

from app.domain.errors import (
    InvalidPhone,
    InvalidRecoveryCode,
    RecoveryFailed,
    RecoveryLocked,
    UnknownToken,
)
from app.domain.kit import Item
from app.models import Event, EventType
from app.services.recovery import MAX_FAILED_ATTEMPTS, issue_recovery_code, recover
from app.services.signup import JoinRequest, join
from app.services.users import get_user_page

pytestmark = pytest.mark.integration

PHONE = "08031234567"
OTHER_VALID_CODE = "KS-2345-6789"


def signed_up(session: Session, ids: tuple[int, int]) -> str:
    """Sign a user up and return their token."""
    camp_id, cohort_id = ids
    request = JoinRequest(phone=PHONE, camp_id=camp_id, cohort_id=cohort_id,
                          sizes={Item.jungle_boots: 4})  # fmt: skip
    return join(session, request, datetime.now(UTC).date()).token


def event_types(session: Session) -> list[EventType]:
    return [event.type for event in session.exec(select(Event).order_by(col(Event.id))).all()]


def test_user_page_shows_the_users_kits(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = signed_up(session, camp_id_and_open_cohort_id)
    page = get_user_page(session, token)
    assert page.camp_name == "Testland"
    assert [(row.item, row.actual_label) for row in page.kits] == [(Item.jungle_boots, "42")]
    assert page.has_recovery_code is False


def test_unknown_token_is_rejected(session: Session) -> None:
    with pytest.raises(UnknownToken):
        get_user_page(session, "not-a-real-token")


def test_recovery_issues_a_new_token_and_kills_the_old_one(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    old_token = signed_up(session, camp_id_and_open_cohort_id)
    code = issue_recovery_code(session, old_token)
    assert get_user_page(session, old_token).has_recovery_code is True

    result = recover(session, "+234 803 123 4567", code.lower(), datetime.now(UTC))

    assert result.token != old_token
    assert get_user_page(session, result.token).user_id == result.user_id
    with pytest.raises(UnknownToken):
        get_user_page(session, old_token)
    assert event_types(session)[-1] == EventType.recovered


def test_recovery_code_is_single_use(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = signed_up(session, camp_id_and_open_cohort_id)
    code = issue_recovery_code(session, token)
    recover(session, PHONE, code, datetime.now(UTC))
    with pytest.raises(RecoveryFailed):
        recover(session, PHONE, code, datetime.now(UTC))


def test_issuing_a_new_code_replaces_the_old_one(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = signed_up(session, camp_id_and_open_cohort_id)
    first = issue_recovery_code(session, token)
    second = issue_recovery_code(session, token)
    with pytest.raises(RecoveryFailed):
        recover(session, PHONE, first, datetime.now(UTC))
    recover(session, PHONE, second, datetime.now(UTC))


def test_wrong_code_fails_and_is_recorded(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = signed_up(session, camp_id_and_open_cohort_id)
    issue_recovery_code(session, token)
    with pytest.raises(RecoveryFailed):
        recover(session, PHONE, OTHER_VALID_CODE, datetime.now(UTC))
    assert event_types(session)[-1] == EventType.recovery_failed


def test_unknown_phone_fails_with_the_same_error(session: Session) -> None:
    with pytest.raises(RecoveryFailed) as caught:
        recover(session, "0809 999 9999", OTHER_VALID_CODE, datetime.now(UTC))
    assert caught.value.message == RecoveryFailed().message


def test_user_without_a_code_cannot_recover(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    signed_up(session, camp_id_and_open_cohort_id)
    with pytest.raises(RecoveryFailed):
        recover(session, PHONE, OTHER_VALID_CODE, datetime.now(UTC))


def test_recovery_locks_after_repeated_failures(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    token = signed_up(session, camp_id_and_open_cohort_id)
    code = issue_recovery_code(session, token)
    for _ in range(MAX_FAILED_ATTEMPTS):
        with pytest.raises(RecoveryFailed):
            recover(session, PHONE, OTHER_VALID_CODE, datetime.now(UTC))
    # Even the right code is refused while locked.
    with pytest.raises(RecoveryLocked):
        recover(session, PHONE, code, datetime.now(UTC))


def test_malformed_input_is_rejected_before_lookup(session: Session) -> None:
    with pytest.raises(InvalidPhone):
        recover(session, "nope", OTHER_VALID_CODE, datetime.now(UTC))
    with pytest.raises(InvalidRecoveryCode):
        recover(session, PHONE, "KS-12", datetime.now(UTC))
