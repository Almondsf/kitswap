"""Append-only event log. Callers commit; payloads never hold phone numbers or tokens."""

from datetime import datetime

from sqlmodel import Session

from app.models import Event, EventPayload, EventType
from app.models._types import utc_now


def record_event(
    session: Session,
    user_id: int | None,
    event_type: EventType,
    payload: EventPayload | None = None,
    at: datetime | None = None,
) -> None:
    """`at` defaults to the current time; pass the caller's `now` when later logic
    (e.g. lockout windows) compares event times against that same clock."""
    session.add(
        Event(user_id=user_id, type=event_type, payload=payload or {}, created_at=at or utc_now())
    )
