"""Canonical JSON and HMAC-SHA256 for the Gaian v2 gateway."""

import base64
import hmac
import json
from collections.abc import Mapping


def canonical_json(payload: Mapping[str, object] | None) -> bytes:
    if payload is None:
        return b""
    ordered = dict(sorted(payload.items()))
    return json.dumps(ordered, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )


def sign_request(
    api_key: str,
    secret: str,
    method: str,
    path: str,
    timestamp: str,
    *,
    query: bytes = b"",
    body: bytes = b"",
) -> str:
    message = (api_key + method.upper() + path).encode("utf-8") + query + body + timestamp.encode()
    digest = hmac.digest(secret.encode("utf-8"), message, "sha256")
    return base64.urlsafe_b64encode(digest).decode("ascii")
