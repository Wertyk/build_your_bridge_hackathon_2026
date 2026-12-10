"""Verify provider notifications and wake the existing payout poller."""

import hmac
import json
import logging
from binascii import unhexlify
from dataclasses import dataclass
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from countersign.application.apply_provider_event import (
    ApplyProviderEvent,
    Provider,
    ProviderEventResult,
)
from countersign.application.ports import Clock

from .routes import READ_ONLY_DETAIL

router = APIRouter(prefix="/webhooks", include_in_schema=False)
_LOG = logging.getLogger(__name__)
_GAIAN_EVENT = "order.status.updated"
_FYSTACK_EVENTS = {
    "withdrawal.executed",
    "withdrawal.confirmed",
    "withdrawal.failed",
    "withdrawal.cancelled",
}


@dataclass(frozen=True)
class WebhookServices:
    apply_event: ApplyProviderEvent
    clock: Clock
    gaian_secret: SecretStr | None
    fystack_public_key: str | None


def _services(request: Request) -> WebhookServices:
    if request.app.state.api_meta.mode == "replay":
        raise HTTPException(403, READ_ONLY_DETAIL, headers={"X-Countersign-Mode": "replay"})
    services = getattr(request.app.state, "webhook_services", None)
    if services is None:
        raise HTTPException(503, "webhook not configured")
    return services


Services = Annotated[WebhookServices, Depends(_services)]


def _json_object(raw: bytes) -> dict:
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid webhook JSON") from None
    if not isinstance(parsed, dict):
        raise HTTPException(400, "Invalid webhook JSON")
    return parsed


def _required_text(data: dict, field: str) -> str:
    value = data.get(field)
    if not isinstance(value, str) or not value.strip():
        raise HTTPException(400, "Invalid webhook event")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise HTTPException(400, "Invalid webhook event") from None
    return value


def _ignored_event(provider: Provider) -> JSONResponse:
    _LOG.info("provider=%s event=unsupported decision=ignored", provider)
    return JSONResponse({"ignored": True})


async def _apply(
    services: WebhookServices, provider: Provider, event: str, resource_id: str, key: str
) -> JSONResponse:
    result = await run_in_threadpool(services.apply_event.run, provider, event, resource_id, key)
    if result == ProviderEventResult.DUPLICATE:
        return JSONResponse({"duplicate": True})
    if result == ProviderEventResult.IGNORED:
        return JSONResponse({"ignored": True})
    return JSONResponse({"accepted": True}, status_code=202)


@router.post("/gaian")
async def gaian_webhook(request: Request, services: Services) -> JSONResponse:
    if not services.gaian_secret:
        raise HTTPException(503, "webhook not configured")
    signature = request.headers.get("X-Gaian-Signature", "")
    if not signature or not signature.isascii():
        raise HTTPException(400, "Invalid webhook signature")

    timestamp = request.headers.get("X-Gaian-Timestamp", "")
    try:
        if not timestamp.isascii() or not timestamp.isdecimal():
            raise ValueError
        seconds = int(timestamp)
    except ValueError:
        raise HTTPException(400, "Invalid webhook timestamp") from None
    now = services.clock.now().timestamp()
    if not now - 300 <= seconds <= now + 300:
        raise HTTPException(400, "Invalid webhook timestamp")

    body = await request.body()
    hmac_key = services.gaian_secret.get_secret_value().encode("utf-8")
    digest = hmac.new(hmac_key, timestamp.encode("ascii") + b"." + body, sha256).hexdigest()
    if not hmac.compare_digest(signature, f"sha256={digest}"):
        raise HTTPException(400, "Invalid webhook signature")

    event = request.headers.get("X-Gaian-Event")
    if not event:
        raise HTTPException(400, "Invalid webhook event")
    if event != _GAIAN_EVENT:
        return _ignored_event("gaian")

    data = _json_object(body)
    order_id = _required_text(data, "orderId")
    updated_at = _required_text(data, "updatedAt")
    status = data.get("status")
    if type(status) is not int:
        raise HTTPException(400, "Invalid webhook event")
    key = f"gaian:{order_id}:{status}:{updated_at}"
    return await _apply(services, "gaian", event, order_id, key)


@router.post("/fystack")
async def fystack_webhook(request: Request, services: Services) -> JSONResponse:
    if not services.fystack_public_key:
        raise HTTPException(503, "webhook not configured")
    signature = request.headers.get("x-webhook-signature")
    if not signature:
        raise HTTPException(400, "Invalid webhook signature")

    data = _json_object(await request.body())
    try:
        canonical = json.dumps(
            data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
    except (ValueError, RecursionError):
        raise HTTPException(400, "Invalid webhook JSON") from None

    verifier = VerifyKey(unhexlify(services.fystack_public_key))
    try:
        verifier.verify(canonical, unhexlify(signature))
    except (BadSignatureError, ValueError):
        raise HTTPException(400, "Invalid webhook signature") from None

    event = _required_text(data, "event")
    if event not in _FYSTACK_EVENTS:
        return _ignored_event("fystack")
    payload = data.get("payload")
    if not isinstance(payload, dict):
        raise HTTPException(400, "Invalid webhook event")
    withdrawal_id = _required_text(payload, "id")
    status, updated_at = payload.get("status"), payload.get("updated_at")
    if isinstance(status, str) and status and isinstance(updated_at, str) and updated_at:
        key = f"fystack:{event}:{withdrawal_id}:{status}:{updated_at}"
    else:
        key = f"fystack:{sha256(canonical).hexdigest()}"
    return await _apply(services, "fystack", event, withdrawal_id, key)
