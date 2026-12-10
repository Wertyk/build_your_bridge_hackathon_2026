"""ASGI application factory."""

from fastapi import FastAPI

from countersign.bootstrap import build_app
from countersign.entrypoints.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    return build_app(settings)
