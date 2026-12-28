"""slowapi limiter. Limits are per client IP and deliberately generous: a whole camp
may share a few mobile-carrier NAT addresses, so tight per-IP limits would lock out
honest users. Password guessing against one account is stopped separately, by the
per-account login lockout in app.services.auth.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

JOIN_LIMIT = "20/minute"
LOGIN_LIMIT = "20/minute"
FORGOT_PASSWORD_LIMIT = "10/minute"
RESET_PASSWORD_LIMIT = "10/minute"

limiter = Limiter(key_func=get_remote_address, storage_uri=get_settings().rate_limit_storage_uri)
KIT_UPDATE_LIMIT = "60/minute"
CONTACT_LIMIT = "30/minute"
SWAP_LIMIT = "20/minute"
