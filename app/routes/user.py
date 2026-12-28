from fastapi import APIRouter, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.domain.errors import NotLoggedIn
from app.routes.deps import CurrentUserId, SessionDep
from app.services.users import get_user_page
from app.web import templates

router = APIRouter()


@router.get("/")
def home(user_id: CurrentUserId) -> Response:
    """Members land on their own page; everyone else on sign-up."""
    return RedirectResponse("/me" if user_id is not None else "/join", status_code=303)


@router.get("/me", response_class=HTMLResponse)
def my_page(request: Request, session: SessionDep, user_id: CurrentUserId) -> Response:
    if user_id is None:
        return RedirectResponse("/login", status_code=303)
    try:
        page = get_user_page(session, user_id)
    except NotLoggedIn:
        return RedirectResponse("/login", status_code=303)
    context = {"page": page, "welcome": request.query_params.get("welcome") == "1"}
    response = templates.TemplateResponse(request, "pages/user.html", context)
    response.headers["Cache-Control"] = "no-store"
    return response
