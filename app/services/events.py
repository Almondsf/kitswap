"""Append-only event log. Callers commit; payloads never hold phone numbers or tokens."""

from sqlmodel import Session

from app.models import Event, EventPayload, EventType


def record_event(
    session: Session,
    user_id: int | None,
    event_type: EventType,
    payload: EventPayload | None = None,
) -> None:
    session.add(Event(user_id=user_id, type=event_type, payload=payload or {}))
