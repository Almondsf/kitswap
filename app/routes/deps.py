"""Request dependencies shared by the routes."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from sqlmodel import Session

from app.db import get_session
from app.domain.errors import NotLoggedIn
from app.services.auth import user_id_for_session
from app.web import COOKIE_NAME

SessionDep = Annotated[Session, Depends(get_session)]


def current_user_id(request: Request, session: SessionDep) -> int | None:
    """The logged-in user's id, or None for visitors and expired/revoked sessions."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        return user_id_for_session(session, token, datetime.now(UTC))
    except NotLoggedIn:
        return None


CurrentUserId = Annotated[int | None, Depends(current_user_id)]
