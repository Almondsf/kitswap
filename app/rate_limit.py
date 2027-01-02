"""slowapi limiter. Limits are per client IP and deliberately generous: a whole camp
may share a few mobile-carrier NAT addresses, so tight per-IP limits would lock out
honest users. Password guessing against one account is stopped separately, by the
per-account login lockout in app.services.auth.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.config import get_settings

FLY_CLIENT_IP_HEADER = "fly-client-ip"

JOIN_LIMIT = "20/minute"
LOGIN_LIMIT = "20/minute"
FORGOT_PASSWORD_LIMIT = "10/minute"
RESET_PASSWORD_LIMIT = "10/minute"


def client_ip(request: Request, *, trust_fly_header: bool) -> str:
    """The visitor's IP. Behind Fly's proxy the socket peer is the proxy itself."""
    if trust_fly_header:
        forwarded = request.headers.get(FLY_CLIENT_IP_HEADER)
        if forwarded:
            return forwarded.strip()
    return get_remote_address(request)


def _rate_limit_key(request: Request) -> str:
    return client_ip(request, trust_fly_header=get_settings().trust_fly_client_ip)


limiter = Limiter(key_func=_rate_limit_key, storage_uri=get_settings().rate_limit_storage_uri)
KIT_UPDATE_LIMIT = "60/minute"
CONTACT_LIMIT = "30/minute"
SWAP_LIMIT = "20/minute"
REPORT_LIMIT = "10/minute"
PAY_LIMIT = "10/minute"
ADMIN_LOGIN_LIMIT = "5/minute"
