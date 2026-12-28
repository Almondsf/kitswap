from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.db import get_session
from app.domain.errors import UnknownToken
from app.services.recovery import issue_recovery_code
from app.services.users import get_user_page
from app.web import COOKIE_NAME, set_identity_cookie, templates, whatsapp_share_url

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]


@router.get("/")
def home(kitswap: Annotated[str | None, Cookie(alias=COOKIE_NAME)] = None) -> Response:
    """Returning visitors land on their own page; everyone else on sign-up."""
    target = f"/u/{kitswap}" if kitswap else "/join"
    return RedirectResponse(target, status_code=303)


@router.get("/u/{token}", response_class=HTMLResponse, name="user_page")
def user_page(request: Request, token: str, session: SessionDep) -> Response:
    try:
        page = get_user_page(session, token)
    except UnknownToken as error:
        return _unknown_token(request, error)
    link = str(request.url_for("user_page", token=token))
    context = {
        "page": page,
        "token": token,
        "link": link,
        "share_url": whatsapp_share_url(f"My KitSwap link (keep it private): {link}"),
        "welcome": request.query_params.get("welcome") == "1",
        "recovered": request.query_params.get("recovered") == "1",
    }
    response = templates.TemplateResponse(request, "pages/user.html", context)
    # Opening the link in a new browser should remember it there too.
    set_identity_cookie(response, token)
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post("/u/{token}/recovery-code", response_class=HTMLResponse)
def show_recovery_code(request: Request, token: str, session: SessionDep) -> Response:
    """Deliberately not POST-redirect-GET: the code exists only in this response.

    Re-submitting just issues another valid code and replaces the previous one.
    """
    try:
        code = issue_recovery_code(session, token)
    except UnknownToken as error:
        return _unknown_token(request, error)
    link = str(request.url_for("user_page", token=token))
    message = f"My KitSwap link (keep it private): {link}\nRecovery code: {code}"
    context = {"code": code, "token": token, "share_url": whatsapp_share_url(message)}
    response = templates.TemplateResponse(request, "pages/recovery_code.html", context)
    response.headers["Cache-Control"] = "no-store"
    return response


def _unknown_token(request: Request, error: UnknownToken) -> Response:
    response = templates.TemplateResponse(
        request, "pages/not_found.html", {"error": error}, status_code=404
    )
    response.delete_cookie(COOKIE_NAME)
    return response
