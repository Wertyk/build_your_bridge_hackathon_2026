"""Export the UI contract from the same routes used by the runtime application."""

from fastapi import FastAPI, Request
from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.types import ASGIApp, Lifespan, Message, Receive, Scope, Send

from . import dto
from .auth import OperatorTokens
from .routes import READ_ONLY_DETAIL, router


def _is_api(scope: Scope) -> bool:
    path = scope["path"]
    root = scope.get("root_path", "").rstrip("/")
    if root and path.startswith(f"{root}/"):
        path = path[len(root) :]
    return path == "/api" or path.startswith("/api/")


class _ApiMode:
    def __init__(self, app: ASGIApp, *, meta: dto.ApiMeta) -> None:
        self._app = app
        self._meta = meta

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _is_api(scope):
            await self._app(scope, receive, send)
            return

        async def send_with_mode(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)["X-Countersign-Mode"] = self._meta.mode
            await send(message)

        if self._meta.mode == "replay" and scope["method"] not in {"GET", "HEAD", "OPTIONS"}:
            response = JSONResponse({"detail": READ_ONLY_DETAIL}, status_code=403)
            await response(scope, receive, send_with_mode)
            return

        await self._app(scope, receive, send_with_mode)


def create_contract_app(
    *, lifespan: Lifespan[FastAPI] | None = None, meta: dto.ApiMeta | None = None
) -> FastAPI:
    app = FastAPI(title="Countersign", lifespan=lifespan)
    if meta is None:
        meta = dto.ApiMeta(mode="live", network="testnet", recorded_at=None, recording=None)
    app.state.api_meta = meta

    @app.exception_handler(500)
    async def internal_error(request: Request, error: Exception) -> PlainTextResponse:
        # Starlette's error middleware generates these responses outside user middleware.
        headers = (
            {"X-Countersign-Mode": request.app.state.api_meta.mode}
            if _is_api(request.scope)
            else None
        )
        return PlainTextResponse("Internal Server Error", status_code=500, headers=headers)

    app.add_middleware(_ApiMode, meta=meta)
    app.state.operator_tokens = OperatorTokens()
    app.include_router(router)
    return app
