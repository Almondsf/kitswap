"""Login, logout, forgot password and reset password pages."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.domain.errors import DomainError, InvalidResetLink
from app.mail import Mailer, get_mailer
from app.rate_limit import FORGOT_PASSWORD_LIMIT, LOGIN_LIMIT, RESET_PASSWORD_LIMIT, limiter
from app.routes.deps import CurrentUserId, SessionDep
from app.services.auth import (
    check_reset_token,
    login,
    logout,
    request_password_reset,
    reset_password,
)
from app.web import COOKIE_NAME, clear_session_cookie, set_session_cookie, templates

router = APIRouter()
FormField = Annotated[str, Form()]
MailerDep = Annotated[Mailer, Depends(get_mailer)]


# --- login / logout ---


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, user_id: CurrentUserId) -> Response:
    if user_id is not None:
        return RedirectResponse("/me", status_code=303)
    reset_done = request.query_params.get("reset") == "1"
    return _page(request, "login.html", {"email": "", "error": None, "reset_done": reset_done})


@router.post("/login", response_class=HTMLResponse)
@limiter.limit(LOGIN_LIMIT)
def submit_login(
    request: Request, session: SessionDep, email: FormField = "", password: FormField = ""
) -> Response:
    try:
        result = login(session, email, password, datetime.now(UTC))
    except DomainError as error:
        context = {"email": email, "error": error, "reset_done": False}
        return _page(request, "login.html", context, status_code=400)
    response = RedirectResponse("/me", status_code=303)
    set_session_cookie(response, result.session_token)
    return response


@router.post("/logout")
def submit_logout(request: Request, session: SessionDep) -> Response:
    token = request.cookies.get(COOKIE_NAME)
    if token:
        logout(session, token)
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response


# --- forgot password ---


@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request) -> Response:
    return _page(request, "forgot_password.html", {"email": "", "error": None})


@router.post("/forgot-password", response_class=HTMLResponse)
@limiter.limit(FORGOT_PASSWORD_LIMIT)
def submit_forgot_password(
    request: Request,
    session: SessionDep,
    mailer: MailerDep,
    background: BackgroundTasks,
    email: FormField = "",
) -> Response:
    try:
        outgoing = request_password_reset(session, email, datetime.now(UTC))
    except DomainError as error:  # malformed address only; says nothing about accounts
        context = {"email": email, "error": error}
        return _page(request, "forgot_password.html", context, status_code=400)
    if outgoing is not None:
        # Sent after the response, so known and unknown emails look identical.
        background.add_task(mailer.send, outgoing)
    return RedirectResponse("/forgot-password/sent", status_code=303)


@router.get("/forgot-password/sent", response_class=HTMLResponse)
def forgot_password_sent(request: Request) -> Response:
    return _page(request, "forgot_password_sent.html", {})


# --- reset password ---


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(request: Request, session: SessionDep, token: str = "") -> Response:
    try:
        check_reset_token(session, token, datetime.now(UTC))
    except InvalidResetLink as error:
        return _page(request, "reset_password.html", {"token": "", "error": error}, status_code=400)
    return _page(request, "reset_password.html", {"token": token, "error": None})


@router.post("/reset-password", response_class=HTMLResponse)
@limiter.limit(RESET_PASSWORD_LIMIT)
def submit_reset_password(
    request: Request, session: SessionDep, token: FormField = "", password: FormField = ""
) -> Response:
    try:
        result = reset_password(session, token, password, datetime.now(UTC))
    except InvalidResetLink as error:
        return _page(request, "reset_password.html", {"token": "", "error": error}, status_code=400)
    except DomainError as error:  # weak password: keep the link usable
        context = {"token": token, "error": error}
        return _page(request, "reset_password.html", context, status_code=400)
    response = RedirectResponse("/me", status_code=303)
    set_session_cookie(response, result.session_token)
    return response


def _page(
    request: Request, name: str, context: dict[str, object], status_code: int = 200
) -> Response:
    response = templates.TemplateResponse(
        request, f"pages/{name}", context, status_code=status_code
    )
    # Login/reset pages may carry an email or a reset token: never cache them.
    response.headers["Cache-Control"] = "no-store"
    return response
