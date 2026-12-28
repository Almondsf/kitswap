from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.domain.errors import DomainError
from app.rate_limit import RECOVER_LIMIT, limiter
from app.services.recovery import recover
from app.web import set_identity_cookie, templates

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/recover", response_class=HTMLResponse)
def recover_page(request: Request) -> Response:
    return _render(request, phone="", error=None)


@router.post("/recover", response_class=HTMLResponse)
@limiter.limit(RECOVER_LIMIT)
def submit_recover(
    request: Request,
    session: SessionDep,
    phone: Annotated[str, Form()] = "",
    code: Annotated[str, Form()] = "",
) -> Response:
    try:
        result = recover(session, phone, code, datetime.now(UTC))
    except DomainError as error:
        # The phone is refilled for convenience; the code never is.
        return _render(request, phone=phone, error=error, status_code=400)
    response = RedirectResponse(f"/u/{result.token}?recovered=1", status_code=303)
    set_identity_cookie(response, result.token)
    return response


def _render(
    request: Request, *, phone: str, error: DomainError | None, status_code: int = 200
) -> Response:
    context = {"phone": phone, "error": error}
    return templates.TemplateResponse(
        request, "pages/recover.html", context, status_code=status_code
    )
