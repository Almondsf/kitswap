from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime
from sqlmodel import Field, SQLModel

from app.models._types import utc_now

SITE_SETTINGS_ID = 1


class SiteSettings(SQLModel, table=True):
    """Settings the admin can change at runtime (single row, id = 1).

    Secrets (Paystack key, SMTP) stay in server config; only switches live here.
    """

    __tablename__ = "site_settings"  # pyright: ignore[reportAssignmentType]  # SQLModel types it as a declared_attr
    __table_args__ = (
        CheckConstraint("id = 1", name="single_row"),
        CheckConstraint("match_price_naira > 0", name="price_positive"),
    )

    id: int = Field(default=SITE_SETTINGS_ID, primary_key=True)
    payments_enabled: bool = Field(default=False, sa_column_kwargs={"server_default": "false"})
    match_price_naira: int = Field(default=300, sa_column_kwargs={"server_default": "300"})
    updated_at: datetime = Field(default_factory=utc_now, sa_type=DateTime(timezone=True))
