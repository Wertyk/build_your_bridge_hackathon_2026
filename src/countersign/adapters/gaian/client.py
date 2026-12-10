"""Signed HTTP requests to the Gaian v2 API."""

from collections.abc import Callable, Mapping
from time import time
from types import TracebackType
from typing import Any, Self, cast
from urllib.parse import quote
from uuid import uuid4

import httpx

from .models import (
    CreatedUser,
    KycSubmission,
    MarketAccess,
    OrderStatus,
    ParsedQr,
    PlacedOrder,
    Quote,
    User,
    VerifiedOrder,
)
from .signing import canonical_json, sign_request

SANDBOX_URL = "https://sandbox.gaian.network"


class GaianError(Exception):
    """Request failure with the provider's request ID and the outgoing attempt ID."""

    def __init__(
        self,
        *,
        status: int | None,
        code: str | None,
        request_id: str | None,
        local_request_id: str | None = None,
    ) -> None:
        self.status = status
        self.code = code
        self.request_id = request_id
        self.local_request_id = local_request_id
        detail = f"HTTP {status}" if status is not None else "transport failure"
        super().__init__(f"Gaian request failed ({detail})")


def _identifier(value: str) -> str:
    if value in ("", ".", ".."):
        raise ValueError("Invalid Gaian identifier")
    return quote(value, safe="")


def _safe_text(value: object, credentials: tuple[str, ...]) -> str | None:
    if not isinstance(value, str) or any(secret and secret in value for secret in credentials):
        return None
    return value


class GaianClient:
    """Reusable synchronous client. Close it directly or use a context manager."""

    def __init__(
        self,
        api_key: str,
        secret: str,
        *,
        base_url: str = SANDBOX_URL,
        clock: Callable[[], float] = time,
        timeout: float = 10.0,
        request_id: Callable[[], str] = lambda: str(uuid4()),
    ) -> None:
        self._api_key = api_key
        self._request_id = request_id
        self._secret = secret
        self._clock = clock
        self._http = httpx.Client(
            base_url=base_url.rstrip("/") + "/api/v2/",
            timeout=timeout,
            follow_redirects=False,
            trust_env=False,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        self._http.close()

    def parse_qr(
        self,
        qr_string: str,
        *,
        country: str | None = None,
        user_id: str | None = None,
        email: str | None = None,
        wallet_address: str | None = None,
        network: str | None = None,
    ) -> ParsedQr:
        payload = {
            "qrString": qr_string,
            "country": country,
            "userId": user_id,
            "email": email,
            "walletAddress": wallet_address,
            "network": network,
        }
        data = self._request("POST", "parseQr", {k: v for k, v in payload.items() if v is not None})
        return cast(ParsedQr, data)

    def create_user(self, payload: Mapping[str, object] | None = None) -> CreatedUser:
        return cast(CreatedUser, self._request("POST", "users", payload))

    def get_user(self, user_id: str) -> User:
        return cast(User, self._request("GET", f"users/{_identifier(user_id)}"))

    def submit_kyc(self, user_id: str, payload: Mapping[str, object]) -> KycSubmission:
        # TODO: Confirm the full KYC submission body schema before modeling its fields.
        return cast(
            KycSubmission, self._request("POST", f"users/{_identifier(user_id)}/kyc", payload)
        )

    def get_market_access(self, user_id: str) -> MarketAccess:
        data = self._request("GET", f"users/{_identifier(user_id)}/markets")
        return cast(MarketAccess, data)

    def create_quote(
        self,
        qr_string: str,
        *,
        amount: float,
        chain_id: int,
        settlement_currency: str,
        user_id: str | None = None,
        from_address: str | None = None,
        country: str | None = None,
        network: str | None = None,
        wallet_address: str | None = None,
        email: str | None = None,
    ) -> Quote:
        # The gateway serializes integral amounts without a fractional part.
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        payload = {
            "qrString": qr_string,
            "amount": amount,
            "chainId": chain_id,
            "settlementCurrency": settlement_currency,
            "userId": user_id,
            "fromAddress": from_address,
            "country": country,
            "network": network,
            "walletAddress": wallet_address,
            "email": email,
        }
        data = self._request("POST", "quote", {k: v for k, v in payload.items() if v is not None})
        return cast(Quote, data)

    def place_order(self, quote_id: str, *, source_asset: str | None = None) -> PlacedOrder:
        payload = {"quoteId": quote_id}
        if source_asset is not None:
            payload["sourceAsset"] = source_asset
        return cast(PlacedOrder, self._request("POST", "orders", payload))

    def verify_order(self, order_id: str, transaction_hash: str) -> VerifiedOrder:
        data = self._request(
            "POST", f"orders/{_identifier(order_id)}/verify", {"transactionHash": transaction_hash}
        )
        return cast(VerifiedOrder, data)

    def get_order_status(self, order_id: str) -> OrderStatus:
        return cast(OrderStatus, self._request("GET", f"orders/{_identifier(order_id)}"))

    def _request(
        self,
        method: str,
        endpoint: str,
        payload: Mapping[str, object] | None = None,
        *,
        params: Mapping[str, str | int] | None = None,
    ) -> dict[str, Any]:
        body = canonical_json(payload)
        request = self._http.build_request(method, endpoint, content=body, params=params)
        # raw_path includes the query. Gaian signs the two components without the '?'.
        path, _, query = request.url.raw_path.partition(b"?")
        timestamp = str(int(self._clock()))
        signature = sign_request(
            self._api_key,
            self._secret,
            request.method,
            path.decode("ascii"),
            timestamp,
            query=query,
            body=body,
        )
        local_request_id = self._request_id()
        request.headers.update(
            {
                "X-Gaian-Key": self._api_key,
                "X-Gaian-Timestamp": timestamp,
                "X-Gaian-Signature": signature,
                # The live sandbox rejects requests without it (400 "missing required header"),
                # although the authentication page calls it optional.
                "X-Request-ID": local_request_id,
            }
        )
        if payload is not None:
            request.headers["Content-Type"] = "application/json"

        try:
            response = self._http.send(request)
        except httpx.TimeoutException:
            code = "TIMEOUT"
        except httpx.RequestError:
            code = "TRANSPORT_ERROR"
        else:
            return self._decode_response(response, signature, local_request_id)
        # Raise outside the handler so a transport error containing credentials is discarded.
        raise GaianError(status=None, code=code, request_id=None, local_request_id=local_request_id)

    def _decode_response(
        self, response: httpx.Response, signature: str, local_request_id: str
    ) -> dict[str, Any]:
        try:
            document = response.json()
        except ValueError:
            document = None
        envelope = document if isinstance(document, dict) else {}
        credentials = (self._api_key, self._secret, signature)
        request_id = _safe_text(envelope.get("requestId"), credentials) or _safe_text(
            response.headers.get("X-Request-ID"), credentials
        )

        error = envelope.get("error")
        if not response.is_success or envelope.get("success") is False or isinstance(error, dict):
            code = _safe_text(error.get("code"), credentials) if isinstance(error, dict) else None
            raise GaianError(
                status=response.status_code,
                code=code,
                request_id=request_id,
                local_request_id=local_request_id,
            )
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise GaianError(
                status=response.status_code,
                code="INVALID_RESPONSE",
                request_id=request_id,
                local_request_id=local_request_id,
            )
        return data
