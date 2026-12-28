from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlmodel import Session

from app.domain.errors import DomainError
from app.domain.kit import Item
from app.rate_limit import JOIN_LIMIT, limiter
from app.routes.deps import CurrentUserId, SessionDep
from app.services.signup import JoinRequest, join, list_join_options
from app.web import set_session_cookie, templates

router = APIRouter()
FormField = Annotated[str, Form()]
SKIPPED = ""
INVALID_ORDINAL = -1  # unparseable input; the service rejects it as InvalidSize


@router.get("/join", response_class=HTMLResponse)
def join_page(request: Request, session: SessionDep, user_id: CurrentUserId) -> Response:
    if user_id is not None:
        return RedirectResponse("/me", status_code=303)
    return _render(request, session, values={}, error=None)


@router.post("/join", response_class=HTMLResponse)
@limiter.limit(JOIN_LIMIT)
def submit_join(
    request: Request,
    session: SessionDep,
    phone: FormField = "",
    email: FormField = "",
    password: FormField = "",
    camp_id: FormField = "",
    cohort_id: FormField = "",
    size_khaki_trousers: FormField = SKIPPED,
    size_khaki_jacket: FormField = SKIPPED,
    size_crested_vest: FormField = SKIPPED,
    size_jungle_boots: FormField = SKIPPED,
    size_canvas_shoes: FormField = SKIPPED,
) -> Response:
    raw_sizes = {
        Item.khaki_trousers: size_khaki_trousers,
        Item.khaki_jacket: size_khaki_jacket,
        Item.crested_vest: size_crested_vest,
        Item.jungle_boots: size_jungle_boots,
        Item.canvas_shoes: size_canvas_shoes,
    }
    join_request = JoinRequest(
        phone=phone,
        email=email,
        password=password,
        camp_id=_optional_int(camp_id),
        cohort_id=_optional_int(cohort_id),
        sizes={item: _size_ordinal(raw) for item, raw in raw_sizes.items()},
    )
    try:
        result = join(session, join_request, datetime.now(UTC))
    except DomainError as error:
        # Everything is refilled for correction except the password.
        values = {"phone": phone, "email": email, "camp_id": camp_id, "cohort_id": cohort_id}
        values.update({f"size_{item.value}": raw for item, raw in raw_sizes.items()})
        return _render(request, session, values=values, error=error, status_code=400)
    response = RedirectResponse("/me?welcome=1", status_code=303)
    set_session_cookie(response, result.session_token)
    return response


def _render(
    request: Request,
    session: Session,
    *,
    values: dict[str, str],
    error: DomainError | None,
    status_code: int = 200,
) -> Response:
    context = {"options": list_join_options(session, _today()), "values": values, "error": error}
    return templates.TemplateResponse(request, "pages/join.html", context, status_code=status_code)


def _today() -> date:
    return datetime.now(UTC).date()


def _optional_int(raw: str) -> int | None:
    return int(raw) if raw.strip().isdigit() else None


def _size_ordinal(raw: str) -> int | None:
    if raw == SKIPPED:
        return None
    return int(raw) if raw.isdigit() else INVALID_ORDINAL
