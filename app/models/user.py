from datetime import datetime

from sqlalchemy import DateTime, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class User(SQLModel, table=True):
    """A corps member: phone, email, camp, cohort (and kit sizes). Nothing else.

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
    # Lower-cased (app.domain.email.normalize_email), one account per email. Never log it.
    email: str = Field(unique=True, max_length=254)
    # Argon2id hash (app.domain.passwords). The password itself is never stored.
    password_hash: str = Field(max_length=255)
    # E.164. Nullable because it is purged 30 days after camp ends. Never log it.
    phone: str | None = Field(default=None, max_length=20)
    camp_id: int = Field(foreign_key="camp.id")
    cohort_id: int = Field(foreign_key="cohort.id")
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
    # Set when enough matches report this account; hidden users neither appear in
    # matches nor can open WhatsApp chats. Cleared by an admin (scripts/reports.py).
    hidden_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # Set when the one-off matching payment succeeds (app/services/billing.py).
    paid_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
