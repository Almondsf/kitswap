from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.domain.errors import AdminInputError
from app.domain.kit import Item
from app.models import Camp, Cohort, Event, EventType, Payment, PaymentStatus, User
from app.services.admin import (
    dashboard,
    find_account,
    list_camps,
    list_cohorts,
    mark_paid_manually,
    rename_camp,
    save_cohort,
    update_payment_settings,
)
from app.services.kits import set_received
from app.services.matches import mark_swapped
from app.services.signup import JoinRequest, join
from app.services.site_settings import get_site_settings

pytestmark = pytest.mark.integration

NOW = datetime.now(UTC)


def member(session: Session, ids: tuple[int, int], n: int, actual: int, received: int) -> int:
    request = JoinRequest(phone=f"0802{n:07d}", email=f"adm{n}@example.com",
                          password="camp kit 2026", camp_id=ids[0], cohort_id=ids[1],
                          sizes={Item.jungle_boots: actual})  # fmt: skip
    user_id = join(session, request, NOW).user_id
    set_received(session, user_id, Item.jungle_boots, received, NOW)
    return user_id


def test_dashboard_counts_users_payments_and_swaps(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    ids = camp_id_and_open_cohort_id
    a = member(session, ids, 1, 4, 6)
    b = member(session, ids, 2, 6, 4)
    member(session, ids, 3, 4, 4)
    mark_paid_manually(session, a, NOW)
    from app.models import Kit

    their_kit = session.exec(select(Kit).where(Kit.user_id == b)).one()
    assert their_kit.id is not None
    mark_swapped(session, a, Item.jungle_boots, their_kit.id, NOW)

    stats = dashboard(session, NOW)
    cohort = next(c for c in stats.cohorts if c.name == "Open Test Cohort")
    assert (cohort.users, cohort.paid, cohort.revenue_naira, cohort.swaps) == (3, 1, 300, 1)
    assert stats.users >= 3 and stats.paid_users >= 1 and stats.revenue_naira >= 300
    assert stats.signups_7d >= 3
    camp = next(c for c in stats.camps if c.name == "Testland")
    assert (camp.users, camp.paid) == (3, 1)


def test_payment_settings_can_be_switched_and_priced(session: Session) -> None:
    update_payment_settings(session, enabled=True, price_naira=500, paystack_configured=True)
    settings = get_site_settings(session)
    assert (settings.payments_enabled, settings.match_price_naira) == (True, 500)


def test_payments_cannot_be_switched_on_without_paystack(session: Session) -> None:
    with pytest.raises(AdminInputError, match="PAYSTACK_SECRET_KEY"):
        update_payment_settings(session, enabled=True, price_naira=300, paystack_configured=False)
    assert get_site_settings(session).payments_enabled is False


@pytest.mark.parametrize("price", [0, -5, 49, 100_001])
def test_unreasonable_prices_are_refused(session: Session, price: int) -> None:
    with pytest.raises(AdminInputError):
        update_payment_settings(session, enabled=False, price_naira=price, paystack_configured=True)


def test_batches_can_be_added_and_redated(session: Session) -> None:
    save_cohort(session, 2027, "a", 1, date(2027, 1, 14), date(2027, 2, 3))
    save_cohort(session, 2027, "A", 1, date(2027, 1, 15), date(2027, 2, 4))
    row = next(c for c in list_cohorts(session) if c.name == "2027 Batch A Stream 1")
    assert (row.camp_starts, row.camp_ends) == (date(2027, 1, 15), date(2027, 2, 4))
    with pytest.raises(AdminInputError):
        save_cohort(session, 2027, "D", 1, date(2027, 1, 14), date(2027, 2, 3))
    with pytest.raises(AdminInputError):
        save_cohort(session, 2027, "B", 2, date(2027, 2, 3), date(2027, 1, 14))


def test_camps_can_be_renamed(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    camp_id, _ = camp_id_and_open_cohort_id
    rename_camp(session, camp_id, "  Iyana-Ipaja Camp  ")
    camp = session.get(Camp, camp_id)
    assert camp is not None and camp.name == "Iyana-Ipaja Camp"
    assert any(c.name == "Iyana-Ipaja Camp" for c in list_camps(session))
    with pytest.raises(AdminInputError):
        rename_camp(session, camp_id, " ")


def test_account_lookup_by_email_or_reference(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 7, 4, 6)
    session.add(Payment(user_id=user_id, reference="ks_lookup1", amount_kobo=30000))
    session.flush()

    by_email = find_account(session, "  ADM7@example.com ")
    by_reference = find_account(session, "ks_lookup1")
    assert by_email is not None and by_reference is not None
    assert by_email.user_id == by_reference.user_id == user_id
    assert [p.reference for p in by_email.payments] == ["ks_lookup1"]
    assert find_account(session, "nobody@example.com") is None
    by_id = find_account(session, f"user:{user_id}")
    assert by_id is not None and by_id.user_id == user_id


def test_manual_mark_as_paid_is_recorded_and_idempotent(
    session: Session, camp_id_and_open_cohort_id: tuple[int, int]
) -> None:
    user_id = member(session, camp_id_and_open_cohort_id, 8, 4, 6)
    mark_paid_manually(session, user_id, NOW)
    mark_paid_manually(session, user_id, NOW + timedelta(minutes=1))

    user = session.get(User, user_id)
    assert user is not None and user.paid_at is not None
    payments = session.exec(select(Payment).where(Payment.user_id == user_id)).all()
    assert len(payments) == 1
    assert payments[0].status == PaymentStatus.paid
    assert payments[0].reference.startswith("manual_")
    events = session.exec(
        select(Event).where(Event.user_id == user_id, Event.type == EventType.paid)
    ).all()
    assert [e.payload for e in events] == [{"amount_naira": 300, "manual": True}]
    assert session.exec(select(Cohort)).first() is not None
