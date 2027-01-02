"""The member's own page and the in-camp actions on it.

Every action is a plain form POST that redirects back to /me (POST-redirect-GET),
so it all works without JavaScript. A failed action re-renders /me with the error.
"""

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.domain.errors import DomainError, NotLoggedIn
from app.domain.kit import Item
from app.models import ReportReason
from app.rate_limit import CONTACT_LIMIT, KIT_UPDATE_LIMIT, REPORT_LIMIT, SWAP_LIMIT, limiter
from app.routes.deps import CurrentUserId, SessionDep
from app.services.billing import pricing
from app.services.kits import add_item, mark_fits, set_received
from app.services.matches import contact_url, mark_swapped, reopen_swap
from app.services.moderation import report_match
from app.services.users import get_user_page
from app.web import templates

router = APIRouter()
FormField = Annotated[str, Form()]
TO_LOGIN = "/login"
TO_ME = "/me"


@router.get("/", response_class=HTMLResponse)
def home(request: Request, session: SessionDep, user_id: CurrentUserId) -> Response:
    """Members go straight to their kit; visitors get the welcome page."""
    if user_id is not None:
        return _redirect(TO_ME)
    return templates.TemplateResponse(request, "pages/home.html", {"pricing": pricing(session)})


@router.get("/me", response_class=HTMLResponse)
def my_page(request: Request, session: SessionDep, user_id: CurrentUserId) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    return render_me(request, session, user_id, error=None)


@router.post("/me/kits/{item}/received")
@limiter.limit(KIT_UPDATE_LIMIT)
def submit_received(
    request: Request,
    session: SessionDep,
    user_id: CurrentUserId,
    item: Item,
    received_size: FormField = "",
) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    ordinal = _ordinal(received_size)
    return _act(
        request,
        session,
        user_id,
        item,
        lambda: set_received(session, user_id, item, ordinal, _now()),
    )


@router.post("/me/kits/{item}/fits")
@limiter.limit(KIT_UPDATE_LIMIT)
def submit_fits(
    request: Request, session: SessionDep, user_id: CurrentUserId, item: Item
) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    return _act(request, session, user_id, item, lambda: mark_fits(session, user_id, item, _now()))


@router.post("/me/kits")
@limiter.limit(KIT_UPDATE_LIMIT)
def submit_add_item(
    request: Request,
    session: SessionDep,
    user_id: CurrentUserId,
    item: Annotated[Item, Form()],
    actual_size: FormField = "",
    received_size: FormField = "",
) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    actual = _ordinal(actual_size)
    received = _ordinal(received_size) if received_size else None
    return _act(
        request,
        session,
        user_id,
        item,
        lambda: add_item(
            session, user_id, item, actual_size=actual, received_size=received, now=_now()
        ),
    )


@router.get("/me/contact/{kit_id}")
@limiter.limit(CONTACT_LIMIT)
def contact(request: Request, session: SessionDep, user_id: CurrentUserId, kit_id: int) -> Response:
    """Re-checks the match, records the click, then hands off to WhatsApp.

    The number is never in our HTML: it exists only in this redirect, for a
    logged-in user who is a mutual match right now.
    """
    if user_id is None:
        return _redirect(TO_LOGIN)
    try:
        url = contact_url(session, user_id, kit_id, _today())
    except DomainError as error:
        return render_me(request, session, user_id, error=error, status_code=400)
    return RedirectResponse(url, status_code=303)


@router.post("/me/kits/{item}/swapped")
@limiter.limit(SWAP_LIMIT)
def submit_swapped(
    request: Request,
    session: SessionDep,
    user_id: CurrentUserId,
    item: Item,
    their_kit_id: FormField = "",
) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    their_id = _ordinal(their_kit_id)
    return _act(
        request,
        session,
        user_id,
        item,
        lambda: mark_swapped(session, user_id, item, their_id, _now()),
    )


@router.post("/me/kits/{item}/reopen")
@limiter.limit(SWAP_LIMIT)
def submit_reopen(
    request: Request, session: SessionDep, user_id: CurrentUserId, item: Item
) -> Response:
    if user_id is None:
        return _redirect(TO_LOGIN)
    return _act(
        request, session, user_id, item, lambda: reopen_swap(session, user_id, item, _now())
    )


@router.post("/me/kits/{item}/report")
@limiter.limit(REPORT_LIMIT)
def submit_report(
    request: Request,
    session: SessionDep,
    user_id: CurrentUserId,
    item: Item,
    their_kit_id: FormField = "",
    reason: FormField = "",
) -> Response:
    """Report a match. They disappear from the reporter's list, and vice versa."""
    if user_id is None:
        return _redirect(TO_LOGIN)
    their_id = _ordinal(their_kit_id)
    chosen = ReportReason(reason) if reason in ReportReason.__members__ else ReportReason.fake
    return _act(
        request,
        session,
        user_id,
        item,
        lambda: report_match(session, user_id, their_id, chosen, _now()),
    )


# --- helpers ---


def _act(
    request: Request, session: Session, user_id: int, item: Item, action: Callable[[], None]
) -> Response:
    """Run one service call; on success redirect back to that item's card.

    The #kit-<item> fragment makes the browser scroll to the card the user just
    changed instead of the top of the page: the no-JavaScript alternative to HTMX.
    On error, re-render /me with the message (shown at the top).
    """
    try:
        action()
    except DomainError as error:
        return render_me(request, session, user_id, error=error, status_code=400)
    return _redirect(f"{TO_ME}#kit-{item.value}")


def render_me(
    request: Request,
    session: Session,
    user_id: int,
    *,
    error: DomainError | None,
    status_code: int = 200,
) -> Response:
    try:
        page = get_user_page(session, user_id, _today())
    except NotLoggedIn:
        return _redirect(TO_LOGIN)
    context = {
        "page": page,
        "error": error,
        "welcome": request.query_params.get("welcome") == "1",
        "just_paid": request.query_params.get("paid") == "1",
    }
    response = templates.TemplateResponse(
        request, "pages/user.html", context, status_code=status_code
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _redirect(url: str) -> Response:
    return RedirectResponse(url, status_code=303)


def _ordinal(raw: str) -> int:
    """Form input to an int; anything else becomes -1, which services reject."""
    return int(raw) if raw.strip().isdigit() else -1


def _now() -> datetime:
    return datetime.now(UTC)


def _today() -> date:
    return _now().date()
