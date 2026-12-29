from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Index, text
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.models._types import utc_now

type EventPayload = dict[str, str | int | bool | None]


class EventType(StrEnum):
    signup = "signup"
    received = "received"
    match_shown = "match_shown"
    wa_click = "wa_click"
    swapped = "swapped"
    swap_reopened = "swap_reopened"
    reported = "reported"
    paid = "paid"
    login = "login"
    login_failed = "login_failed"
    password_reset_requested = "password_reset_requested"
    password_reset = "password_reset"


class Event(SQLModel, table=True):
    """Append-only log of user-visible actions; metrics are computed from it.

    Payloads must never contain phone numbers, emails, passwords or tokens.
    """

    __table_args__ = (Index("ix_event_type_created_at", "type", "created_at"),)

    id: int | None = Field(default=None, primary_key=True)
    # SET NULL so metrics survive if a user row is ever deleted.
    user_id: int | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL", index=True
    )
    type: EventType = Field(sa_type=SAEnum(EventType, name="event_type"))
    payload: EventPayload = Field(
        default_factory=dict,
        sa_type=JSONB,
        sa_column_kwargs={"server_default": text("'{}'::jsonb")},
    )
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
