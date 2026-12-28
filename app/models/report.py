from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, UniqueConstraint
from sqlalchemy import Enum as SAEnum
from sqlmodel import Field, SQLModel

from app.models._types import utc_now


class ReportReason(StrEnum):
    wrong_number = "wrong_number"
    abusive = "abusive"
    fake = "fake"


class Report(SQLModel, table=True):
    """A user reporting one of their matches. One report per reporter per person."""

    __table_args__ = (
        UniqueConstraint(
            "reporter_user_id",
            "reported_user_id",
            name="uq_report_reporter_user_id_reported_user_id",
        ),
    )

    id: int | None = Field(default=None, primary_key=True)
    reporter_user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    reported_user_id: int = Field(foreign_key="user.id", ondelete="CASCADE", index=True)
    reason: ReportReason = Field(sa_type=SAEnum(ReportReason, name="report_reason"))
    created_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
