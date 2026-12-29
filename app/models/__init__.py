"""SQLModel tables. Importing this package registers every table on SQLModel.metadata."""

from app.models import _types as _types  # must stay first: sets naming convention
from app.models.auth import LoginSession, PasswordReset
from app.models.camp import Camp
from app.models.cohort import Cohort
from app.models.event import Event, EventPayload, EventType
from app.models.kit import Kit
from app.models.payment import Payment, PaymentStatus
from app.models.report import Report, ReportReason
from app.models.site_settings import SiteSettings
from app.models.user import User

__all__ = [
    "Camp",
    "Cohort",
    "Event",
    "EventPayload",
    "EventType",
    "Kit",
    "LoginSession",
    "PasswordReset",
    "Payment",
    "PaymentStatus",
    "Report",
    "ReportReason",
    "SiteSettings",
    "User",
]
