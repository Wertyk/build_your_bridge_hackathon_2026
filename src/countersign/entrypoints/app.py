"""ASGI application factory."""

from fastapi import FastAPI

from countersign.bootstrap import build_app


def create_app() -> FastAPI:
    return build_app()
