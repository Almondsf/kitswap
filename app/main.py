"""App factory and router registration."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="KitSwap")

    @app.get("/health")
    def health() -> dict[str, str]:
        # Liveness only. A DB readiness check can come with deployment, via a service.
        return {"status": "ok"}

    return app


app = create_app()
