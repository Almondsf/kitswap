from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Index, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, SQLModel

from app.domain.kit import Item, KitStatus
from app.models._types import utc_now


class Kit(SQLModel, table=True):
    """One item for one user. Sizes are ordinals into app.domain.sizes.SIZE_LABELS."""

    __table_args__ = (
        UniqueConstraint("user_id", "item", name="uq_kit_user_id_item"),
        Index("ix_kit_item_status", "item", "status"),
        CheckConstraint("actual_size >= 0", name="actual_size_non_negative"),
        CheckConstraint("received_size >= 0", name="received_size_non_negative"),
    )

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE")
    item: Item = Field(sa_type=SAEnum(Item, name="kit_item"))
    actual_size: int
    received_size: int | None = None
    status: KitStatus = Field(
        default=KitStatus.pending,
        sa_type=SAEnum(KitStatus, name="kit_status"),
        sa_column_kwargs={"server_default": KitStatus.pending.value},
    )
    # Set on both kits of a swap, so either person can reopen it and swaps can be
    # counted. SET NULL: deleting a user must not delete the other person's kit.
    swapped_with_user_id: int | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
    updated_at: datetime = Field(
        default_factory=utc_now,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"onupdate": utc_now},
    )
