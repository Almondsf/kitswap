from datetime import datetime

from sqlalchemy import DateTime, Index
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class User(SQLModel, table=True):
    """A corps member. Only phone, camp, cohort (and kit sizes) are collected.

    The table name `user` is reserved in Postgres; SQLAlchemy quotes it, but raw SQL
    must write "user".
    """

    __table_args__ = (Index("ix_user_camp_id_cohort_id", "camp_id", "cohort_id"),)

    id: int | None = Field(default=None, primary_key=True)
    # Secret identity token (secrets.token_urlsafe(16)). Never log it.
    token: str = Field(unique=True, max_length=64)
    # E.164. Nullable because it is purged 30 days after camp ends. Never log it.
    phone: str | None = Field(default=None, max_length=20)
    camp_id: int = Field(foreign_key="camp.id")
    cohort_id: int = Field(foreign_key="cohort.id")
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
