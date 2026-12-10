"""Signed HTTP requests to the Fystack API."""

import json
from collections.abc import Callable, Mapping
from time import time
from types import TracebackType
from typing import Any, Self, cast
from urllib.parse import quote

import httpx

from .models import Wallet, WalletCreation, Withdrawal
from .signing import sign_request

SANDBOX_URL = "https://api.enterprise-sandbox.fystack.io/api/v1"

type JsonObject = dict[str, Any]
type JsonCollection = JsonObject | list[JsonObject]


class FystackError(Exception):
    """Fystack rejected a request or its result could not be read."""

    def __init__(
        self, *, status: int | None, code: int | str | None, request_id: str | None
    ) -> None:
        self.status = status
        self.code = code
        self.request_id = request_id
        detail = f"HTTP {status}" if status is not None else "transport failure"
        super().__init__(f"Fystack request failed ({detail})")

    @property
    def provider_request_id(self) -> str | None:
        """The safe request ID from Fystack, if the response supplied one."""
        return self.request_id


def _identifier(value: str) -> str:
    if value in ("", ".", ".."):
        raise ValueError("Invalid Fystack identifier")
    return quote(value, safe="")


def _safe_text(value: object, credentials: tuple[str, ...]) -> str | None:
    if not isinstance(value, str) or any(secret and secret in value for secret in credentials):
        return None
    return value


class FystackClient:
    """Reusable synchronous client. Close it directly or use a context manager."""

    def __init__(
        self,
        api_key: str,
        secret: str,
        *,
        base_url: str = SANDBOX_URL,
        clock: Callable[[], float] = time,
        timeout: float = 10.0,
    ) -> None:
        self._api_key = api_key
        self._secret = secret
        self._clock = clock
        url = httpx.URL(base_url)
        if url.path == "/":
            url = url.copy_with(path="/api/v1")
        self._http = httpx.Client(
            base_url=url,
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

    def list_networks(self) -> JsonCollection:
        # TODO: Model the catalog fields once the Networks reference is available locally.
        return self._request("GET", "networks")

    def list_assets(self) -> JsonCollection:
        # TODO: Model the catalog fields once the Assets reference is available locally.
        return self._request("GET", "assets")

    def list_wallets(
        self,
        workspace_id: str,
        *,
        wallet_type: str | None = None,
        limit: int | None = None,
        offset: int | None = None,
    ) -> list[Wallet]:
        filters = {"wallet_type": wallet_type, "limit": limit, "offset": offset}
        data = self._request(
            "GET",
            f"workspaces/{_identifier(workspace_id)}/wallets",
            params={key: value for key, value in filters.items() if value is not None},
            expected=list,
        )
        return cast(list[Wallet], data)

    def create_wallet(
        self,
        name: str,
        *,
        wallet_type: str,
        wallet_purpose: str | None = None,
        gas_sponsorship_enabled: bool | None = None,
        sweep_task_id: str | None = None,
    ) -> WalletCreation:
        payload = {
            "name": name,
            "wallet_type": wallet_type,
            "wallet_purpose": wallet_purpose,
            "gas_sponsorship_enabled": gas_sponsorship_enabled,
            "sweep_task_id": sweep_task_id,
        }
        data = self._request(
            "POST", "wallets", {k: v for k, v in payload.items() if v is not None}, expected=dict
        )
        return cast(WalletCreation, data)

    def get_wallet_creation_status(self, wallet_id: str) -> WalletCreation:
        data = self._request(
            "GET", f"wallets/creation-status/{_identifier(wallet_id)}", expected=dict
        )
        return cast(WalletCreation, data)

    def request_withdrawal(
        self,
        wallet_id: str,
        *,
        asset_id: str,
        amount: str,
        recipient_address: str,
        idempotency_key: str,
    ) -> Withdrawal:
        """Use the same persisted idempotency key on each attempt for this withdrawal."""
        if not idempotency_key.strip():
            raise ValueError("Fystack withdrawal requires an idempotency key")
        payload = {
            "asset_id": asset_id,
            "amount": amount,
            "recipient_address": recipient_address,
        }
        data = self._request(
            "POST",
            f"wallets/{_identifier(wallet_id)}/request-withdrawal",
            payload,
            idempotency_key=idempotency_key,
            expected=dict,
            unwrap_withdrawal=True,
        )
        return cast(Withdrawal, data)

    def get_withdrawal_status(self, wallet_id: str, withdrawal_id: str) -> Withdrawal:
        data = self._request(
            "GET",
            f"wallets/{_identifier(wallet_id)}/withdrawals/{_identifier(withdrawal_id)}",
            expected=dict,
        )
        return cast(Withdrawal, data)

    def _request(
        self,
        method: str,
        endpoint: str,
        payload: JsonObject | None = None,
        *,
        params: Mapping[str, str | int] | None = None,
        idempotency_key: str | None = None,
        expected: type | tuple[type, ...] = (dict, list),
        unwrap_withdrawal: bool = False,
    ) -> JsonCollection:
        body = b""
        if payload is not None:
            body = json.dumps(
                payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        request = self._http.build_request(method, endpoint, content=body, params=params)
        path = request.url.raw_path.split(b"?", 1)[0].decode("ascii")
        timestamp = str(int(self._clock()))
        signature = sign_request(self._secret, request.method, path, timestamp, body=body)
        request.headers.update(
            {
                "ACCESS-API-KEY": self._api_key,
                "ACCESS-TIMESTAMP": timestamp,
                "ACCESS-SIGN": signature,
            }
        )
        if payload is not None:
            request.headers["Content-Type"] = "application/json"
        if idempotency_key is not None:
            request.headers["X-Idempotency-Key"] = idempotency_key

        try:
            response = self._http.send(request)
        except httpx.TimeoutException:
            code = "TIMEOUT"
        except httpx.RequestError:
            code = "TRANSPORT_ERROR"
        else:
            return self._decode_response(
                response, signature, expected, unwrap_withdrawal=unwrap_withdrawal
            )
        # Raise outside the handler so a transport error containing credentials is discarded.
        raise FystackError(status=None, code=code, request_id=None)

    def _decode_response(
        self,
        response: httpx.Response,
        signature: str,
        expected: type | tuple[type, ...],
        *,
        unwrap_withdrawal: bool,
    ) -> JsonCollection:
        try:
            document = response.json()
        except ValueError:
            document = None
        envelope = document if isinstance(document, dict) else {}
        credentials = (self._api_key, self._secret, signature)
        request_id = (
            _safe_text(envelope.get("requestId"), credentials)
            or _safe_text(envelope.get("request_id"), credentials)
            or _safe_text(response.headers.get("X-Request-ID"), credentials)
        )

        if not response.is_success or envelope.get("success") is False:
            raw_code = envelope.get("code")
            code = raw_code if type(raw_code) is int else _safe_text(raw_code, credentials)
            raise FystackError(status=response.status_code, code=code, request_id=request_id)
        data = envelope.get("data") if envelope.get("success") is True else document
        if unwrap_withdrawal and isinstance(data, dict):
            data = data.get("withdrawal", data)
            withdrawal_id = data.get("id") if isinstance(data, dict) else None
            if not isinstance(withdrawal_id, str) or not withdrawal_id.strip():
                data = None
        if not isinstance(data, expected):
            raise FystackError(
                status=response.status_code, code="INVALID_RESPONSE", request_id=request_id
            )
        return data
