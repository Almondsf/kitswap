"""Login, logout, sessions and password reset.

Sessions are random tokens in an HttpOnly cookie; the database holds only their
HMAC, so they can be revoked (logout, password reset). Failed logins are counted
from `login_failed` events, so the lockout needs no extra table.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import delete, func, update
from sqlmodel import Session, col, select

from app.config import get_settings
from app.domain.credentials import new_token
from app.domain.email import normalize_email
from app.domain.errors import InvalidEmail, InvalidResetLink, LoginFailed, LoginLocked, NotLoggedIn
from app.domain.passwords import DUMMY_HASH, hash_password, validate_password, verify_password
from app.mail import OutgoingEmail
from app.models import Event, EventType, LoginSession, PasswordReset, User
from app.services.events import record_event
from app.services.identity import hash_secret

logger = logging.getLogger(__name__)

SESSION_LIFETIME = timedelta(days=30)
MAX_FAILED_LOGINS = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
RESET_LINK_LIFETIME = timedelta(hours=1)
MAX_RESET_EMAILS_PER_HOUR = 3


@dataclass(frozen=True)
class LoginResult:
    user_id: int
    session_token: str  # goes into the cookie; never stored or logged


# --- sessions ---


def start_session(session: Session, user_id: int, now: datetime) -> str:
    """Add a login session (caller commits) and return its token."""
    token = new_token()
    session.add(
        LoginSession(
            user_id=user_id,
            token_hash=hash_secret(token),
            created_at=now,
            expires_at=now + SESSION_LIFETIME,
        )
    )
    return token


def user_id_for_session(session: Session, token: str, now: datetime) -> int:
    login_session = session.exec(
        select(LoginSession).where(LoginSession.token_hash == hash_secret(token))
    ).first()
    if login_session is None or login_session.expires_at <= now:
        raise NotLoggedIn()
    return login_session.user_id


def logout(session: Session, token: str) -> None:
    session.exec(delete(LoginSession).where(col(LoginSession.token_hash) == hash_secret(token)))
    session.commit()


# --- login ---


def login(session: Session, raw_email: str, password: str, now: datetime) -> LoginResult:
    user = _find_user_by_email(session, raw_email)
    if user is None or user.id is None:
        verify_password(DUMMY_HASH, password)  # same cost as a real check: no timing leak
        _record_failure(session, None, now)
        raise LoginFailed()
    if _is_locked(session, user, now):
        raise LoginLocked()
    if not verify_password(user.password_hash, password):
        _record_failure(session, user.id, now)
        raise LoginFailed()
    token = start_session(session, user.id, now)
    record_event(session, user.id, EventType.login)
    session.commit()
    logger.info("login user_id=%s", user.id)
    return LoginResult(user_id=user.id, session_token=token)


def _find_user_by_email(session: Session, raw_email: str) -> User | None:
    try:
        email = normalize_email(raw_email)
    except InvalidEmail:
        return None
    return session.exec(select(User).where(User.email == email)).first()


def _record_failure(session: Session, user_id: int | None, now: datetime) -> None:
    record_event(session, user_id, EventType.login_failed, at=now)
    session.commit()


def _is_locked(session: Session, user: User, now: datetime) -> bool:
    failures = session.exec(
        select(func.count())
        .select_from(Event)
        .where(
            Event.user_id == user.id,
            Event.type == EventType.login_failed,
            col(Event.created_at) >= now - LOCKOUT_WINDOW,
            col(Event.created_at) <= now,
        )
    ).one()
    return failures >= MAX_FAILED_LOGINS


# --- password reset ---


def request_password_reset(session: Session, raw_email: str, now: datetime) -> OutgoingEmail | None:
    """Create a reset link and return the email to send, or None if nothing to send.

    The caller must show the same response either way, so the page never reveals
    whether an email has an account.
    """
    email = normalize_email(raw_email)
    user = session.exec(select(User).where(User.email == email)).first()
    if user is None or user.id is None or _too_many_resets(session, user.id, now):
        return None
    _cancel_open_resets(session, user.id, now)
    token = new_token()
    session.add(
        PasswordReset(
            user_id=user.id,
            token_hash=hash_secret(token),
            created_at=now,
            expires_at=now + RESET_LINK_LIFETIME,
        )
    )
    record_event(session, user.id, EventType.password_reset_requested)
    session.commit()
    logger.info("password reset requested user_id=%s", user.id)
    return _reset_email(user.email, token)


def check_reset_token(session: Session, token: str, now: datetime) -> None:
    """Raise InvalidResetLink unless the link is unused and unexpired."""
    _open_reset(session, token, now)


def reset_password(session: Session, token: str, new_password: str, now: datetime) -> LoginResult:
    reset = _open_reset(session, token, now)
    validate_password(new_password)
    user = session.get(User, reset.user_id)
    if user is None or user.id is None:
        raise InvalidResetLink()
    user.password_hash = hash_password(new_password)
    reset.used_at = now
    session.add(user)
    session.add(reset)
    # A reset means the password may be known to someone else: end every session.
    session.exec(delete(LoginSession).where(col(LoginSession.user_id) == user.id))
    session_token = start_session(session, user.id, now)
    record_event(session, user.id, EventType.password_reset)
    session.commit()
    logger.info("password reset user_id=%s", user.id)
    return LoginResult(user_id=user.id, session_token=session_token)


def _open_reset(session: Session, token: str, now: datetime) -> PasswordReset:
    reset = session.exec(
        select(PasswordReset).where(PasswordReset.token_hash == hash_secret(token))
    ).first()
    if reset is None or reset.used_at is not None or reset.expires_at <= now:
        raise InvalidResetLink()
    return reset


def _too_many_resets(session: Session, user_id: int, now: datetime) -> bool:
    recent = session.exec(
        select(func.count())
        .select_from(PasswordReset)
        .where(
            PasswordReset.user_id == user_id,
            col(PasswordReset.created_at) >= now - timedelta(hours=1),
        )
    ).one()
    return recent >= MAX_RESET_EMAILS_PER_HOUR


def _cancel_open_resets(session: Session, user_id: int, now: datetime) -> None:
    session.exec(
        update(PasswordReset)
        .where(col(PasswordReset.user_id) == user_id, col(PasswordReset.used_at).is_(None))
        .values(used_at=now)
    )


def _reset_email(to: str, token: str) -> OutgoingEmail:
    link = f"{get_settings().public_base_url}/reset-password?token={token}"
    body = (
        "Someone (hopefully you) asked to reset your KitSwap password.\n\n"
        f"Choose a new password here (the link works once, for 1 hour):\n{link}\n\n"
        "If you didn't ask for this, ignore this email. Your password won't change."
    )
    return OutgoingEmail(to=to, subject="Reset your KitSwap password", body=body)
