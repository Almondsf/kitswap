"""Admin pages at /admin: track numbers and change a few things.

Access: a single admin password (ADMIN_PASSWORD). Without it set, /admin is a 404.
Login sets a stateless signed cookie (12 h, path /admin, SameSite=Strict). The signing
key includes the password, so changing ADMIN_PASSWORD logs every admin out.
"""

import contextlib
import hmac
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.domain.admin_token import ADMIN_SESSION_LIFETIME, admin_token_is_valid, make_admin_token
from app.domain.credentials import keyed_hash
from app.domain.errors import AdminInputError, DomainError, PaymentNotConfirmed
from app.paystack import PaymentGateway, get_gateway
from app.rate_limit import ADMIN_LOGIN_LIMIT, limiter
from app.routes.deps import SessionDep
from app.services import admin as admin_service
from app.services.billing import confirm_payment, pricing
from app.services.moderation import list_reported_users, unhide_user
from app.web import app_settings, templates

router = APIRouter(prefix="/admin")
ADMIN_COOKIE = "kitswap_admin"
FormField = Annotated[str, Form()]
MESSAGES = {
    "settings": "Payment settings saved.",
    "batch": "Batch saved.",
    "camp": "Camp renamed.",
    "unhidden": "Account restored.",
    "paid": "Account marked as paid.",
    "rechecked": "Payment confirmed with Paystack.",
}


# --- access ---------------------------------------------------------------------


def _admin_key(request: Request) -> bytes:
    settings = app_settings(request)
    if settings.admin_password is None:
        raise HTTPException(status_code=404)
    secret = settings.secret_key.get_secret_value().encode()
    return keyed_hash(secret, "admin:" + settings.admin_password.get_secret_value()).encode()


def is_admin(request: Request) -> bool:
    key = _admin_key(request)  # 404 when admin is disabled
    token = request.cookies.get(ADMIN_COOKIE, "")
    return admin_token_is_valid(key, token, datetime.now(UTC))


AdminDep = Annotated[bool, Depends(is_admin)]


def _to_login() -> Response:
    return RedirectResponse("/admin/login", status_code=303)


def _page(
    request: Request, name: str, context: dict[str, object], status_code: int = 200
) -> Response:
    context.setdefault("message", MESSAGES.get(request.query_params.get("ok", "")))
    context.setdefault("error", None)
    response = templates.TemplateResponse(
        request, f"pages/admin/{name}.html", context, status_code=status_code
    )
    response.headers["Cache-Control"] = "no-store"
    return response


def _done(path: str, key: str) -> Response:
    return RedirectResponse(f"{path}?ok={key}", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request) -> Response:
    _admin_key(request)
    return _page(request, "login", {})


@router.post("/login", response_class=HTMLResponse)
@limiter.limit(ADMIN_LOGIN_LIMIT)
def login(request: Request, password: FormField = "") -> Response:
    key = _admin_key(request)
    expected = app_settings(request).admin_password
    assert expected is not None  # _admin_key 404s otherwise
    if not hmac.compare_digest(password.encode(), expected.get_secret_value().encode()):
        return _page(request, "login", {"error": "That password isn't right."}, status_code=400)
    response = RedirectResponse("/admin", status_code=303)
    response.set_cookie(
        ADMIN_COOKIE,
        make_admin_token(key, datetime.now(UTC)),
        max_age=int(ADMIN_SESSION_LIFETIME.total_seconds()),
        path="/admin",
        httponly=True,
        secure=True,
        samesite="strict",
    )
    return response


@router.post("/logout")
def logout(request: Request) -> Response:
    _admin_key(request)
    response = _to_login()
    response.delete_cookie(
        ADMIN_COOKIE, path="/admin", httponly=True, secure=True, samesite="strict"
    )
    return response


# --- dashboard and settings ----------------------------------------------------------


@router.get("", response_class=HTMLResponse)
def dashboard(request: Request, session: SessionDep, admin: AdminDep) -> Response:
    if not admin:
        return _to_login()
    stats = admin_service.dashboard(session, datetime.now(UTC))
    return _page(request, "dashboard", {"stats": stats, "pricing": pricing(session)})


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, session: SessionDep, admin: AdminDep) -> Response:
    if not admin:
        return _to_login()
    return _settings(request, session, error=None)


@router.post("/settings", response_class=HTMLResponse)
def save_settings(
    request: Request,
    session: SessionDep,
    admin: AdminDep,
    price_naira: FormField = "",
    payments_enabled: FormField = "",
) -> Response:
    if not admin:
        return _to_login()
    try:
        admin_service.update_payment_settings(
            session,
            enabled=payments_enabled == "on",
            price_naira=int(price_naira) if price_naira.strip().isdigit() else 0,
            paystack_configured=app_settings(request).paystack_secret_key is not None,
        )
    except AdminInputError as error:
        return _settings(request, session, error=error.message, status_code=400)
    return _done("/admin/settings", "settings")


def _settings(
    request: Request, session: SessionDep, *, error: str | None, status_code: int = 200
) -> Response:
    context: dict[str, object] = {
        "pricing": pricing(session),
        "paystack_configured": app_settings(request).paystack_secret_key is not None,
        "error": error,
    }
    return _page(request, "settings", context, status_code)


# --- batches and camps -------------------------------------------------------------


@router.get("/batches", response_class=HTMLResponse)
def batches(request: Request, session: SessionDep, admin: AdminDep) -> Response:
    if not admin:
        return _to_login()
    return _page(request, "batches", {"cohorts": admin_service.list_cohorts(session)})


@router.post("/batches", response_class=HTMLResponse)
def save_batch(
    request: Request,
    session: SessionDep,
    admin: AdminDep,
    year: FormField = "",
    batch: FormField = "",
    stream: FormField = "",
    camp_starts: FormField = "",
    camp_ends: FormField = "",
) -> Response:
    if not admin:
        return _to_login()
    try:
        admin_service.save_cohort(
            session, _int(year), batch, _int(stream), _date(camp_starts), _date(camp_ends)
        )
    except AdminInputError as error:
        context = {"cohorts": admin_service.list_cohorts(session), "error": error.message}
        return _page(request, "batches", context, status_code=400)
    return _done("/admin/batches", "batch")


@router.get("/camps", response_class=HTMLResponse)
def camps(request: Request, session: SessionDep, admin: AdminDep) -> Response:
    if not admin:
        return _to_login()
    return _page(request, "camps", {"camps": admin_service.list_camps(session)})


@router.post("/camps/{camp_id}", response_class=HTMLResponse)
def rename_camp(
    request: Request, session: SessionDep, admin: AdminDep, camp_id: int, name: FormField = ""
) -> Response:
    if not admin:
        return _to_login()
    try:
        admin_service.rename_camp(session, camp_id, name)
    except AdminInputError as error:
        context = {"camps": admin_service.list_camps(session), "error": error.message}
        return _page(request, "camps", context, status_code=400)
    return _done("/admin/camps", "camp")


# --- reports and payments ---------------------------------------------------------------


@router.get("/reports", response_class=HTMLResponse)
def reports(request: Request, session: SessionDep, admin: AdminDep) -> Response:
    if not admin:
        return _to_login()
    return _page(request, "reports", {"reported": list_reported_users(session)})


@router.post("/reports/{user_id}/unhide")
def unhide(session: SessionDep, admin: AdminDep, user_id: int) -> Response:
    if not admin:
        return _to_login()
    with contextlib.suppress(DomainError):  # account already gone: nothing to restore
        unhide_user(session, user_id)
    return _done("/admin/reports", "unhidden")


@router.get("/payments", response_class=HTMLResponse)
def payments(request: Request, session: SessionDep, admin: AdminDep, q: str = "") -> Response:
    if not admin:
        return _to_login()
    account = admin_service.find_account(session, q) if q.strip() else None
    return _page(request, "payments", {"query": q, "account": account, "searched": bool(q.strip())})


@router.post("/payments/{user_id}/mark-paid")
def mark_paid(session: SessionDep, admin: AdminDep, user_id: int) -> Response:
    if not admin:
        return _to_login()
    try:
        admin_service.mark_paid_manually(session, user_id, datetime.now(UTC))
    except AdminInputError:
        return _done("/admin/payments", "missing")
    return _done("/admin/payments", "paid")


@router.post("/payments/recheck", response_class=HTMLResponse)
def recheck(
    request: Request,
    session: SessionDep,
    admin: AdminDep,
    gateway: Annotated[PaymentGateway, Depends(get_gateway)],
    reference: FormField = "",
) -> Response:
    if not admin:
        return _to_login()
    try:
        confirm_payment(session, reference, gateway, datetime.now(UTC))
    except PaymentNotConfirmed as error:
        account = admin_service.find_account(session, reference)
        context = {"query": reference, "account": account, "searched": True, "error": error.message}
        return _page(request, "payments", context, status_code=400)
    return _done("/admin/payments", "rechecked")


def _int(raw: str) -> int:
    return int(raw) if raw.strip().isdigit() else 0


def _date(raw: str) -> date:
    try:
        return date.fromisoformat(raw.strip())
    except ValueError as error:
        raise AdminInputError("Dates must look like 2027-01-14.") from error
