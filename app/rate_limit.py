"""slowapi limiter. Limits are per client IP and deliberately generous: a whole camp
may share a few mobile-carrier NAT addresses, so tight per-IP limits would lock out
honest users. Account-level brute force on recovery is stopped separately, by the
recovery service's per-account lockout.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

JOIN_LIMIT = "20/minute"
RECOVER_LIMIT = "10/minute"

limiter = Limiter(key_func=get_remote_address, storage_uri=get_settings().rate_limit_storage_uri)
