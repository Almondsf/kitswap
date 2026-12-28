"""HTTP plumbing shared by routes: templates, identity cookie, security middleware."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from fastapi import Request, Response
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

APP_DIR = Path(__file__).resolve().parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
STATIC_DIR = APP_DIR / "static"

COOKIE_NAME = "kitswap"
COOKIE_MAX_AGE = int(timedelta(days=365).total_seconds())
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

SECURITY_HEADERS = {
    # same-origin, not no-referrer: tokens in /u/... URLs never leak to wa.me or
    # other sites, while same-origin form POSTs keep a real Origin header (with
    # no-referrer, browsers send "Origin: null", which the CSRF check rejects).
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


def set_identity_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=COOKIE_MAX_AGE,
        httponly=True,
        secure=True,
        samesite="lax",
    )


def whatsapp_share_url(text: str) -> str:
    """wa.me link with no number: WhatsApp asks who to send it to ("Message yourself")."""
    return f"https://wa.me/?text={quote(text)}"


def is_trusted_origin(*, origin: str | None, referer: str | None, host: str) -> bool:
    """CSRF check for state-changing requests: the request must come from our own site.

    Uses Origin when present, else Referer. If a (very old) browser sends neither,
    the request is allowed: SameSite=Lax cookies still block cross-site posts that
    rely on the cookie, and token-in-URL actions can't be forged without the token.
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
    if request.method in UNSAFE_METHODS and not is_trusted_origin(
        origin=request.headers.get("origin"),
        referer=request.headers.get("referer"),
        host=request.headers.get("host", ""),
    ):
        response: Response = HTMLResponse("Request blocked: it didn't come from KitSwap.", 403)
    else:
        response = await call_next(request)
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    return response
