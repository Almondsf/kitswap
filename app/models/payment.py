from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class PaymentStatus(StrEnum):
    pending = "pending"
    paid = "paid"
    failed = "failed"


class Payment(SQLModel, table=True):
    """One Paystack checkout attempt. A user may have several; one paid row unlocks matching."""

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    # Our reference, sent to Paystack and echoed back in callbacks and webhooks.
    reference: str = Field(unique=True, max_length=64)
    amount_kobo: int
    currency: str = Field(default="NGN", max_length=3)
    status: PaymentStatus = Field(
        default=PaymentStatus.pending,
        sa_type=SAEnum(PaymentStatus, name="payment_status"),
        sa_column_kwargs={"server_default": PaymentStatus.pending.value},
    )
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
    paid_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
