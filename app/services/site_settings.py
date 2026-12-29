"""Runtime settings stored in the database (admin-editable, take effect immediately)."""

from sqlmodel import Session

from app.models.site_settings import SITE_SETTINGS_ID, SiteSettings


def get_site_settings(session: Session) -> SiteSettings:
    """The single settings row; created with defaults if missing (payments off, ₦300)."""
    settings = session.get(SiteSettings, SITE_SETTINGS_ID)
    if settings is None:
        settings = SiteSettings()
        session.add(settings)
        session.flush()
    return settings
