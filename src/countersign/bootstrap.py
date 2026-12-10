"""Compose the application's infrastructure and entry point dependencies."""

from pathlib import Path

from fastapi import FastAPI

from countersign.adapters.http.health import router as health_router
from countersign.adapters.http.static import WEB_DIST, mount_web_app


def build_app(*, web_dist: Path = WEB_DIST) -> FastAPI:
    app = FastAPI(title="Countersign")
    app.include_router(health_router)
    mount_web_app(app, web_dist)
    return app
