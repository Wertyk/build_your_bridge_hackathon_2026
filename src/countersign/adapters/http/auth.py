"""Authenticate state-changing requests and resolve the operator's name."""

from collections.abc import Awaitable, Callable
from hashlib import sha256
from hmac import compare_digest
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_BEARER = HTTPBearer(auto_error=False)


class OperatorTokens:
    def __init__(self, value: str = "") -> None:
        tokens: dict[bytes, str] = {}
        for entry in value.split(",") if value else ():
            name, _, token = entry.partition(":")
            name, token = name.strip(), token.strip()
            digest = sha256(token.encode("utf-8")).digest()
            if not name or not token or digest in tokens:
                raise ValueError("OPERATOR_TOKENS must contain unique tokens in name:token pairs")
            tokens[digest] = name
        self._tokens = tokens

    def authenticate(self, candidate: str) -> str | None:
        operator = None
        supplied = sha256(candidate.encode("utf-8")).digest()
        for token, name in self._tokens.items():
            if compare_digest(token, supplied):
                operator = name
        return operator


async def require_operator(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_BEARER)],
) -> str:
    operator = getattr(request.state, "operator", None)
    if operator is not None:
        return operator
    operator = (
        request.app.state.operator_tokens.authenticate(credentials.credentials)
        if credentials
        else None
    )
    if operator is None:
        raise HTTPException(
            401, "A valid operator token is required", headers={"WWW-Authenticate": "Bearer"}
        )
    return operator


class OperatorRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()
        if "POST" not in self.methods:
            return handle

        async def authenticate_first(request: Request) -> Response:
            # FastAPI reads JSON before solving dependencies. Authorize before processing any body.
            request.state.operator = await require_operator(request, await _BEARER(request))
            return await handle(request)

        return authenticate_first
