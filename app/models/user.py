from datetime import datetime

from sqlalchemy import DateTime, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class User(SQLModel, table=True):
    """A corps member. Only phone, camp, cohort (and kit sizes) are collected.

    The table name `user` is reserved in Postgres; SQLAlchemy quotes it, but raw SQL
    must write "user".
    """

    __table_args__ = (
        Index("ix_user_camp_id_cohort_id", "camp_id", "cohort_id"),
        # One phone per cohort; the DB enforces it so concurrent signups can't race.
        # Purged phones are NULL, and NULLs never collide.
        UniqueConstraint("cohort_id", "phone", name="uq_user_cohort_id_phone"),
    )

    id: int | None = Field(default=None, primary_key=True)
    # HMAC-SHA256 of the identity token (app.domain.credentials.keyed_hash).
    # The token itself is never stored. Never log either.
    token_hash: str = Field(unique=True, max_length=64)
    # HMAC of the current one-time recovery code; None until the user creates one.
    recovery_code_hash: str | None = Field(default=None, max_length=64)
    # E.164. Nullable because it is purged 30 days after camp ends. Never log it.
    phone: str | None = Field(default=None, max_length=20)
    camp_id: int = Field(foreign_key="camp.id")
    cohort_id: int = Field(foreign_key="cohort.id")
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
