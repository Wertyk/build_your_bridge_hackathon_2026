"""HMAC-SHA256 for Fystack's ACCESS-SIGN header."""

import base64
import hmac


def sign_request(secret: str, method: str, path: str, timestamp: str, *, body: bytes = b"") -> str:
    canonical = f"method={method.upper()}&path={path}&timestamp={timestamp}&body=".encode()
    digest = hmac.digest(secret.encode("utf-8"), canonical + body, "sha256")
    return base64.b64encode(digest.hex().encode("ascii")).decode("ascii")
