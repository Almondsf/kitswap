"""Login sessions and password-reset links. Only token hashes are stored."""

from datetime import datetime

from sqlalchemy import DateTime
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class LoginSession(SQLModel, table=True):
    """One logged-in browser. The cookie holds the token; this row holds its HMAC."""

    __tablename__ = "login_session"  # pyright: ignore[reportAssignmentType]  # SQLModel types it as a declared_attr

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    token_hash: str = Field(unique=True, max_length=64)
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))


class PasswordReset(SQLModel, table=True):
    """A single-use, short-lived password-reset link sent by email."""

    __tablename__ = "password_reset"  # pyright: ignore[reportAssignmentType]  # as above

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    token_hash: str = Field(unique=True, max_length=64)
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    used_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
