"""Compose the application's infrastructure and entry point dependencies."""

from fastapi import FastAPI

from countersign.adapters.http.health import router as health_router


def build_app() -> FastAPI:
    app = FastAPI(title="Countersign")
    app.include_router(health_router)
    return app
