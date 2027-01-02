"""App factory: middleware, routers, static files, rate limiting."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded

from app.background import start_startup_purge
from app.config import Settings, get_settings
from app.logging_setup import install_redaction
from app.rate_limit import limiter
from app.routes import admin, auth, join, payments, seo, user
from app.web import STATIC_DIR, security_middleware, templates


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    # Uvicorn has configured logging by now, so its handlers exist to be filtered.
    install_redaction()
    start_startup_purge(enabled=get_settings().purge_phones_on_startup)
    yield


def rate_limited(request: Request, exc: Exception) -> Response:
    return templates.TemplateResponse(request, "pages/rate_limited.html", {}, status_code=429)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    docs_enabled = settings.env == "dev"
    app = FastAPI(
        title="KitSwap",
        lifespan=lifespan,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
    )
    app.state.settings = settings
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limited)
    app.middleware("http")(security_middleware)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(user.router)
    app.include_router(join.router)
    app.include_router(auth.router)
    app.include_router(seo.router)
    app.include_router(payments.router)
    app.include_router(admin.router)

    @app.get("/health")
    def health() -> dict[str, str]:
        # Liveness only. A DB readiness check can come with deployment, via a service.
        return {"status": "ok"}

    return app


app = create_app()
