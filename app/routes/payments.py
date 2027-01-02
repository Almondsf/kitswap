"""One-off payment: start checkout, return from Paystack, Paystack webhook."""

import json
import logging
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from fastapi.responses import JSONResponse, RedirectResponse

from app.domain.errors import DomainError, PaymentNotConfirmed
from app.mail import Mailer, get_mailer
from app.paystack import PaymentGateway, get_gateway, signature_is_valid
from app.rate_limit import PAY_LIMIT, limiter
from app.routes.deps import CurrentUserId, SessionDep
from app.routes.user import render_me
from app.services.billing import confirm_payment, receipt_email, start_checkout
from app.web import app_settings

logger = logging.getLogger(__name__)
router = APIRouter()
GatewayDep = Annotated[PaymentGateway, Depends(get_gateway)]
MailerDep = Annotated[Mailer, Depends(get_mailer)]


@router.post("/me/pay")
@limiter.limit(PAY_LIMIT)
def pay(
    request: Request, session: SessionDep, user_id: CurrentUserId, gateway: GatewayDep
) -> Response:
    if user_id is None:
        return RedirectResponse("/login", status_code=303)
    callback = app_settings(request).public_base_url.rstrip("/") + "/me/pay/callback"
    try:
        checkout_url = start_checkout(session, user_id, gateway, callback)
    except DomainError as error:
        return render_me(request, session, user_id, error=error, status_code=400)
    return RedirectResponse(checkout_url, status_code=303)


@router.get("/me/pay/callback")
def payment_callback(
    request: Request,
    session: SessionDep,
    user_id: CurrentUserId,
    gateway: GatewayDep,
    mailer: MailerDep,
    background: BackgroundTasks,
    reference: str = "",
) -> Response:
    """Paystack sends the user back here; confirm with Paystack before unlocking."""
    try:
        result = confirm_payment(session, reference, gateway, datetime.now(UTC))
    except PaymentNotConfirmed as error:
        if user_id is None:
            return RedirectResponse("/login", status_code=303)
        return render_me(request, session, user_id, error=error, status_code=400)
    if result.newly_paid:
        background.add_task(mailer.send, receipt_email(result))
    return RedirectResponse("/me?paid=1", status_code=303)


@router.post("/webhooks/paystack")
async def paystack_webhook(
    request: Request,
    session: SessionDep,
    gateway: GatewayDep,
    mailer: MailerDep,
    background: BackgroundTasks,
) -> Response:
    """Server-to-server confirmation, in case the user never came back from Paystack.

    Always answers 200 for genuine (signed) calls, so Paystack stops retrying.
    """
    raw = await request.body()
    secret = app_settings(request).paystack_secret_key
    signature = request.headers.get("x-paystack-signature")
    if secret is None or not signature_is_valid(secret.get_secret_value(), raw, signature):
        logger.warning("paystack webhook with bad signature rejected")
        return JSONResponse({"ok": False}, status_code=401)
    try:
        payload = json.loads(raw)
    except ValueError:
        return JSONResponse({"ok": True})
    data = payload.get("data") if isinstance(payload, dict) else None
    reference = data.get("reference") if isinstance(data, dict) else None
    if payload.get("event") != "charge.success" or not isinstance(reference, str):
        return JSONResponse({"ok": True})
    try:
        result = confirm_payment(session, reference, gateway, datetime.now(UTC))
    except PaymentNotConfirmed:
        return JSONResponse({"ok": True})
    if result.newly_paid:
        background.add_task(mailer.send, receipt_email(result))
    return JSONResponse({"ok": True})
