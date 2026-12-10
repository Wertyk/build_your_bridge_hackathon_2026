"""The live Gaian gateway requires X-Request-ID on every call (found in the M0 spike, 2026-12-10)."""

import httpx
import respx

from countersign.adapters.gaian.client import GaianClient

QR = "00020101021238600010A00000072701300006970407011697040000000000180208QRIBFTTA53037045802VN63047A5B"


@respx.mock
def test_every_request_carries_a_request_id() -> None:
    route = respx.post("https://sandbox.gaian.network/api/v2/parseQr").mock(
        return_value=httpx.Response(200, json={"success": True, "requestId": "r", "data": {}})
    )
    ids = iter(["req-1", "req-2"])
    with GaianClient(
        "key", "secret", clock=lambda: 1765280000, request_id=lambda: next(ids)
    ) as client:
        client.parse_qr(QR)
        client.parse_qr(QR)
    assert [call.request.headers["X-Request-ID"] for call in route.calls] == ["req-1", "req-2"]


@respx.mock
def test_default_request_id_is_unique() -> None:
    route = respx.post("https://sandbox.gaian.network/api/v2/parseQr").mock(
        return_value=httpx.Response(200, json={"success": True, "requestId": "r", "data": {}})
    )
    with GaianClient("key", "secret") as client:
        client.parse_qr(QR)
        client.parse_qr(QR)
    first, second = (call.request.headers["X-Request-ID"] for call in route.calls)
    assert first and second and first != second
