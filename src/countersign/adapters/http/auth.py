"""Authenticate state-changing requests and resolve the operator's name."""

from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable
from hashlib import sha256
from hmac import compare_digest
from math import ceil
from threading import Lock
from time import monotonic
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .dto import ErrorResponse, OperatorIdentity

_BEARER = HTTPBearer(auto_error=False)
_WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_WINDOW_SECONDS = 60
OPERATOR_UNAUTHORIZED = {
    "model": ErrorResponse,
    "description": "A valid operator token is required.",
    "headers": {"WWW-Authenticate": {"schema": {"type": "string", "example": "Bearer"}}},
}
operator_router = APIRouter()


class WriteRateLimiter:
    def __init__(
        self, per_operator: int, per_ip: int, *, clock: Callable[[], float] | None = None
    ) -> None:
        self._per_operator = per_operator
        self._per_ip = per_ip
        self._clock = clock if clock is not None else monotonic
        self._operators: OrderedDict[str, deque[float]] = OrderedDict()
        self._ips: OrderedDict[str | None, deque[float]] = OrderedDict()
        self._lock = Lock()

    @staticmethod
    def _active_requests[Key](
        buckets: OrderedDict[Key, deque[float]], key: Key, cutoff: float
    ) -> deque[float]:
        # Buckets are ordered by their most recent admitted request.
        while buckets and next(iter(buckets.values()))[-1] <= cutoff:
            buckets.popitem(last=False)
        requests = buckets.get(key, deque())
        while requests and requests[0] <= cutoff:
            requests.popleft()
        return requests

    def check(self, operator: str, ip: str | None) -> None:
        with self._lock:
            now = self._clock()
            cutoff = now - _WINDOW_SECONDS
            operator_requests = self._active_requests(self._operators, operator, cutoff)
            ip_requests = self._active_requests(self._ips, ip, cutoff)
            retry_after = max(
                operator_requests[0] - cutoff
                if len(operator_requests) >= self._per_operator
                else 0,
                ip_requests[0] - cutoff if len(ip_requests) >= self._per_ip else 0,
            )
            if retry_after:
                raise HTTPException(
                    429,
                    "Write request limit reached. Try again shortly.",
                    headers={"Retry-After": str(ceil(retry_after))},
                )
            operator_requests.append(now)
            ip_requests.append(now)
            self._operators[operator] = operator_requests
            self._ips[ip] = ip_requests
            self._operators.move_to_end(operator)
            self._ips.move_to_end(ip)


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


@operator_router.get(
    "/operator", response_model=OperatorIdentity, responses={401: OPERATOR_UNAUTHORIZED}
)
def get_operator(operator: Annotated[str, Depends(require_operator)]) -> OperatorIdentity:
    return OperatorIdentity(name=operator)


class OperatorRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()
        if not (self.methods & _WRITE_METHODS):
            return handle

        async def authenticate_first(request: Request) -> Response:
            # FastAPI reads JSON before solving dependencies. Authorize before processing any body.
            operator = await require_operator(request, await _BEARER(request))
            request.state.operator = operator
            request.app.state.write_rate_limiter.check(
                operator, request.client.host if request.client else None
            )
            return await handle(request)

        return authenticate_first
