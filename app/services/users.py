"""The user's own page: their camp, cohort and kit rows."""

from dataclasses import dataclass

from sqlmodel import Session, col, select

from app.domain.kit import Item, KitStatus
from app.domain.sizes import ITEM_NAMES, size_label
from app.models import Camp, Cohort, Kit
from app.services.identity import find_user_by_token


@dataclass(frozen=True)
class KitRow:
    item: Item
    name: str
    actual_label: str
    received_label: str | None
    status: KitStatus


@dataclass(frozen=True)
class UserPage:
    user_id: int
    camp_name: str
    cohort_name: str
    kits: list[KitRow]
    has_recovery_code: bool


def get_user_page(session: Session, token: str) -> UserPage:
    user = find_user_by_token(session, token)
    assert user.id is not None
    camp = session.get(Camp, user.camp_id)
    cohort = session.get(Cohort, user.cohort_id)
    kits = session.exec(select(Kit).where(Kit.user_id == user.id).order_by(col(Kit.id))).all()
    return UserPage(
        user_id=user.id,
        camp_name=camp.name if camp else "",
        cohort_name=cohort.name if cohort else "",
        kits=[_kit_row(kit) for kit in kits],
        has_recovery_code=user.recovery_code_hash is not None,
    )


def _kit_row(kit: Kit) -> KitRow:
    received = kit.received_size
    return KitRow(
        item=kit.item,
        name=ITEM_NAMES[kit.item],
        actual_label=size_label(kit.item, kit.actual_size),
        received_label=size_label(kit.item, received) if received is not None else None,
        status=kit.status,
    )
