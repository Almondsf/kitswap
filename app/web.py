"""HTTP plumbing shared by routes: templates, identity cookie, security middleware."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from app.config import Settings

APP_DIR = Path(__file__).resolve().parent
STATIC_DIR = APP_DIR / "static"


def app_settings(request: Request) -> Settings:
    """The settings the app was created with (create_app stores them on app.state)."""
    return request.app.state.settings


def _site_context(request: Request) -> dict[str, object]:
    """Values every page needs for search engines and link previews."""
    settings = app_settings(request)
    base_url = settings.public_base_url.rstrip("/")
    return {
        "site_base_url": base_url,
        "site_indexable": settings.indexing_allowed,
        "canonical_url": base_url + request.url.path,
        # Header link only; /me still checks the session properly.
        "has_session_cookie": bool(request.cookies.get(COOKIE_NAME)),
    }


templates = Jinja2Templates(directory=APP_DIR / "templates", context_processors=[_site_context])

COOKIE_NAME = "kitswap_session"
# Matches app.services.auth.SESSION_LIFETIME; the server-side expiry is authoritative.
COOKIE_MAX_AGE = int(timedelta(days=30).total_seconds())
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
WEBHOOK_PREFIX = "/webhooks/"

SECURITY_HEADERS = {
    # same-origin, not no-referrer: reset-link tokens in URLs never leak to other
    # sites, while same-origin form POSTs keep a real Origin header (with
    # no-referrer, browsers send "Origin: null", which the CSRF check rejects).
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, httponly=True, secure=True, samesite="lax")


def is_trusted_origin(*, origin: str | None, referer: str | None, host: str) -> bool:
    """CSRF check for state-changing requests: the request must come from our own site.

    Uses Origin when present, else Referer. If a (very old) browser sends neither,
    the request is allowed: SameSite=Lax cookies still block cross-site posts that
    rely on the session cookie.
    """
    source = origin if origin is not None else referer
    if source is None:
        return True
    if source == "null":
        return False
    return urlsplit(source).netloc == host


async def security_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    # Payment-provider webhooks come from their servers; their signature is the check.
    is_webhook = request.url.path.startswith(WEBHOOK_PREFIX)
    if (
        request.method in UNSAFE_METHODS
        and not is_webhook
        and not is_trusted_origin(
            origin=request.headers.get("origin"),
            referer=request.headers.get("referer"),
            host=request.headers.get("host", ""),
        )
    ):
        response: Response = HTMLResponse("Request blocked: it didn't come from KitSwap.", 403)
    else:
        response = await call_next(request)
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response
