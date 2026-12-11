"""Serve the landing page and the built Vite application."""

import mimetypes
from pathlib import Path

from fastapi import FastAPI, Request
from starlette._utils import get_route_path
from starlette.exceptions import HTTPException
from starlette.responses import RedirectResponse, Response
from starlette.routing import Match, Mount
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

WEB_DIST = Path(__file__).resolve().parents[4] / "web" / "dist"
LANDING_DIR = Path(__file__).resolve().parents[4] / "landing"


class _AppFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path == "assets" or path.startswith("assets/"):
                raise
            return await super().get_response("index.html", scope)


class _LandingFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        if any(part.startswith(".") for part in Path(path).parts):
            raise HTTPException(status_code=404)
        return await super().get_response(path, scope)


class _LandingMount(Mount):
    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        match, child_scope = super().matches(scope)
        if match is Match.NONE:
            return match, child_scope
        namespace = get_route_path(scope).lstrip("/").partition("/")[0]
        # A catch-all mount would otherwise take precedence over slash redirects and 405s.
        if namespace in {"api", "app", "healthz", "webhooks"}:
            return Match.NONE, {}
        return match, child_scope


async def _missing_build(_request: Request) -> Response:
    raise HTTPException(
        status_code=404,
        detail="Web app is not built. Run npm run build in countersign/web.",
    )


def mount_web_app(app: FastAPI, dist: Path) -> None:
    if not (dist / "index.html").is_file():
        app.add_route("/app", _missing_build, include_in_schema=False)
        app.add_route("/app/{path:path}", _missing_build, include_in_schema=False)
        return

    files = _AppFiles(directory=dist)

    async def index(request: Request) -> Response:
        return await files.get_response("index.html", request.scope)

    app.add_route("/app", index, include_in_schema=False)
    app.mount("/app", files, name="web")


def mount_landing(app: FastAPI, directory: Path) -> None:
    if not (directory / "index.html").is_file():

        async def redirect_to_app(_request: Request) -> Response:
            return RedirectResponse("/app/", status_code=307)

        app.add_route("/", redirect_to_app, include_in_schema=False)
        return

    if mimetypes.guess_type("font.woff2")[0] != "font/woff2":
        mimetypes.add_type("font/woff2", ".woff2")
    files = _LandingFiles(directory=directory, html=True)
    app.router.routes.append(_LandingMount("/", app=files, name="landing"))
