"""Serve the built Vite application and its client-side routes."""

from pathlib import Path

from fastapi import FastAPI, Request
from starlette.exceptions import HTTPException
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

WEB_DIST = Path(__file__).resolve().parents[4] / "web" / "dist"


class _AppFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as exc:
            if exc.status_code != 404 or path == "assets" or path.startswith("assets/"):
                raise
            return await super().get_response("index.html", scope)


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
