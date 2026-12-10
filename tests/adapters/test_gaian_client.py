import base64
import hmac
import json
import logging
from pathlib import Path
from typing import get_type_hints

import httpx
import pytest
from test_gaian_signing import (
    API_KEY,
    QUERY_SIGNATURE,
    QUOTE_BODY,
    QUOTE_SIGNATURE,
    SECRET,
    TIMESTAMP,
    USER_SIGNATURE,
)

from countersign.adapters.gaian import GaianClient, GaianError

BASE_URL = "https://sandbox.gaian.network"
TX_HASH = "0" * 64
FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "gaian"


@pytest.fixture
def client():
    with GaianClient(API_KEY, SECRET, clock=lambda: int(TIMESTAMP) + 0.9) as api:
        yield api


def test_sends_signed_bytes(respx_mock, client):
    route = respx_mock.post(f"{BASE_URL}/api/v2/quote").respond(
        json={"data": {"quoteId": "quote_123"}}
    )

    assert client.create_quote(
        "...",
        amount=250000,
        chain_id=8453,
        settlement_currency="USDC",
        user_id="user_01H8XGJWBWBAQ4ZP",
    ) == {"quoteId": "quote_123"}

    request = route.calls.last.request
    assert request.content == QUOTE_BODY
    assert request.headers["Content-Type"] == "application/json"
    assert request.headers["X-Gaian-Key"] == API_KEY
    assert request.headers["X-Gaian-Timestamp"] == TIMESTAMP
    assert request.headers["X-Gaian-Signature"] == QUOTE_SIGNATURE


def test_sends_empty_body(respx_mock, client):
    route = respx_mock.get(f"{BASE_URL}/api/v2/users/123").respond(
        json={"data": {"id": "123", "kycStatus": "APPROVED"}}
    )

    assert client.get_user("123")["kycStatus"] == "APPROVED"
    request = route.calls.last.request
    assert request.content == b""
    assert request.headers["X-Gaian-Signature"] == USER_SIGNATURE


def test_create_user_from_sandbox_recording(respx_mock, client):
    recorded = json.loads((FIXTURE_DIR / "live" / "create-user.json").read_text())
    route = respx_mock.post(f"{BASE_URL}/api/v2/users").respond(
        json={"success": True, "requestId": "req_create_user", "data": recorded}
    )

    created = client.create_user()

    assert created == recorded
    assert created["userId"] == recorded["userId"]
    assert route.calls.last.request.content == b""
    assert "Content-Type" not in route.calls.last.request.headers
    created_type = get_type_hints(GaianClient.create_user)["return"]
    assert created_type.__required_keys__ == {"userId"}
    assert get_type_hints(created_type) == {"userId": str}


def test_get_user_from_sandbox_recording(respx_mock, client):
    recorded = json.loads((FIXTURE_DIR / "live" / "get-user.json").read_text())
    user_id = recorded["id"]
    respx_mock.get(f"{BASE_URL}/api/v2/users/{user_id}").respond(
        json={"success": True, "requestId": "req_get_user", "data": recorded}
    )

    user = client.get_user(user_id)

    assert user == recorded
    assert user["id"] == user_id
    assert user["kycStatus"] == "APPROVED"
    user_type = get_type_hints(GaianClient.get_user)["return"]
    assert user_type.__required_keys__ == {"id", "kycStatus"}
    assert "email" in user_type.__optional_keys__
    assert recorded.keys() <= get_type_hints(user_type).keys()


def test_signs_query_in_wire_order(respx_mock, client):
    route = respx_mock.get(f"{BASE_URL}/api/v2/orders?status=success&page=2").respond(
        json={"data": {}}
    )

    client._request("GET", "orders", params={"status": "success", "page": 2})

    request = route.calls.last.request
    assert request.url.query == b"status=success&page=2"
    assert request.headers["X-Gaian-Signature"] == QUERY_SIGNATURE


def test_signs_encoded_path_and_query_on_custom_base_url(respx_mock):
    route = respx_mock.get("https://gaian.test/proxy/api/v2/users/test%2Fuser").respond(
        json={"data": {}}
    )
    with GaianClient(API_KEY, SECRET, base_url="https://gaian.test/proxy/") as api:
        api._request("GET", "users/test%2Fuser", params={"ref": "a +/₫"})

    request = route.calls.last.request
    assert request.url.raw_path == b"/proxy/api/v2/users/test%2Fuser?ref=a+%2B%2F%E2%82%AB"
    timestamp = request.headers["X-Gaian-Timestamp"]
    message = (
        f"{API_KEY}GET/proxy/api/v2/users/test%2Fuserref=a+%2B%2F%E2%82%AB{timestamp}".encode()
    )
    expected = base64.urlsafe_b64encode(hmac.digest(SECRET.encode(), message, "sha256")).decode()
    assert request.headers["X-Gaian-Signature"] == expected


@pytest.mark.parametrize(
    ("method", "path", "call", "body", "response_name"),
    [
        (
            "POST",
            "parseQr",
            lambda c: c.parse_qr("TEST QR", country="VN"),
            {"qrString": "TEST QR", "country": "VN"},
            "parse_qr",
        ),
        ("POST", "users", lambda c: c.create_user({}), {}, "user"),
        (
            "POST",
            "users/user_123/kyc",
            lambda c: c.submit_kyc("user_123", {"type": "PASSPORT"}),
            {"type": "PASSPORT"},
            "kyc",
        ),
        (
            "GET",
            "users/user_123/markets",
            lambda c: c.get_market_access("user_123"),
            None,
            "markets",
        ),
        (
            "POST",
            "quote",
            lambda c: c.create_quote(
                "TEST QR",
                amount=250000,
                chain_id=148,
                settlement_currency="USDC",
                user_id="user_123",
                from_address="TEST_VAULT",
            ),
            {
                "qrString": "TEST QR",
                "amount": 250000,
                "chainId": 148,
                "settlementCurrency": "USDC",
                "userId": "user_123",
                "fromAddress": "TEST_VAULT",
            },
            "quote",
        ),
        (
            "POST",
            "orders",
            lambda c: c.place_order("quote_123", source_asset="USDC"),
            {"quoteId": "quote_123", "sourceAsset": "USDC"},
            "order",
        ),
        (
            "POST",
            "orders/order_123/verify",
            lambda c: c.verify_order("order_123", TX_HASH),
            {"transactionHash": TX_HASH},
            "verify",
        ),
        ("GET", "orders/order_123", lambda c: c.get_order_status("order_123"), None, "status"),
    ],
    ids=["parse-qr", "user", "kyc", "markets", "stellar-quote", "order", "verify", "order-status"],
)
def test_scenario_endpoints(respx_mock, client, method, path, call, body, response_name):
    responses = json.loads((FIXTURE_DIR / "responses.json").read_text())
    response = responses[response_name]
    route = respx_mock.request(method, f"{BASE_URL}/api/v2/{path}").respond(json=response)

    assert call(client) == response["data"]
    request = route.calls.last.request
    if body is None:
        assert request.content == b""
    else:
        assert json.loads(request.content) == body
    assert request.headers["X-Gaian-Signature"].endswith("=")


@pytest.mark.parametrize("status", [403, 503])
def test_api_error_exposes_safe_metadata(respx_mock, client, caplog, status):
    def respond(request):
        signature = request.headers["X-Gaian-Signature"]
        return httpx.Response(
            status,
            json={
                "success": False,
                "requestId": "req_gaian_123",
                "error": {
                    "code": "UPSTREAM_ERROR",
                    "message": f"Echo {API_KEY} {SECRET} {signature}",
                },
            },
        )

    route = respx_mock.get(f"{BASE_URL}/api/v2/users/123").mock(side_effect=respond)
    with caplog.at_level(logging.DEBUG), pytest.raises(GaianError) as caught:
        client.get_user("123")

    error = caught.value
    assert (error.status, error.code, error.request_id) == (
        status,
        "UPSTREAM_ERROR",
        "req_gaian_123",
    )
    assert error.local_request_id == route.calls.last.request.headers["X-Request-ID"]
    assert error.local_request_id != error.request_id
    for value in (API_KEY, SECRET, route.calls.last.request.headers["X-Gaian-Signature"]):
        assert value not in str(error) + repr(error) + caplog.text


def test_redacts_sensitive_error_metadata(respx_mock, client):
    respx_mock.get(f"{BASE_URL}/api/v2/users/123").respond(
        401, json={"requestId": USER_SIGNATURE, "error": {"code": f"key {API_KEY}"}}
    )

    with pytest.raises(GaianError) as caught:
        client.get_user("123")

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (401, None, None)


def test_non_json_error_uses_request_id_header(respx_mock, client):
    respx_mock.get(f"{BASE_URL}/api/v2/users/123").respond(
        502, text="gateway error", headers={"X-Request-ID": "req_proxy_123"}
    )

    with pytest.raises(GaianError) as caught:
        client.get_user("123")

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (
        502,
        None,
        "req_proxy_123",
    )


def test_does_not_follow_redirects(respx_mock, client):
    route = respx_mock.get(f"{BASE_URL}/api/v2/users/123").respond(
        307, headers={"Location": "https://elsewhere.test/redirect"}
    )

    with pytest.raises(GaianError, match="HTTP 307"):
        client.get_user("123")

    assert route.call_count == 1


@pytest.mark.parametrize(
    ("exception_type", "expected_code"),
    [(httpx.ReadTimeout, "TIMEOUT"), (httpx.ConnectError, "TRANSPORT_ERROR")],
)
def test_transport_errors_are_sanitized(respx_mock, client, caplog, exception_type, expected_code):
    def fail(request):
        raise exception_type(f"{API_KEY} {SECRET} {request.headers['X-Gaian-Signature']}")

    route = respx_mock.get(f"{BASE_URL}/api/v2/users/123").mock(side_effect=fail)
    with caplog.at_level(logging.DEBUG), pytest.raises(GaianError) as caught:
        try:
            client.get_user("123")
        except GaianError:
            logging.getLogger(__name__).exception("Mocked request failed")
            raise

    error = caught.value
    assert (error.status, error.code, error.request_id) == (None, expected_code, None)
    assert error.local_request_id == route.calls.last.request.headers["X-Request-ID"]
    assert route.call_count == 1
    assert error.__context__ is None
    for value in (API_KEY, SECRET, route.calls.last.request.headers["X-Gaian-Signature"]):
        assert value not in str(error) + repr(error) + caplog.text


def test_float_quote_amount_matches_gateway_integer_json(respx_mock, client):
    route = respx_mock.post(f"{BASE_URL}/api/v2/quote").respond(json={"data": {}})

    client.create_quote("TEST QR", amount=250000.0, chain_id=148, settlement_currency="USDC")

    assert b'"amount":250000,' in route.calls.last.request.content


@pytest.mark.parametrize(
    ("response", "code"),
    [
        ({"success": False, "error": {"code": "USER_NOT_FOUND"}}, "USER_NOT_FOUND"),
        ({"success": True, "data": []}, "INVALID_RESPONSE"),
    ],
    ids=["logical-error", "invalid-envelope"],
)
def test_non_success_payload_with_http_200(respx_mock, client, response, code):
    route = respx_mock.get(f"{BASE_URL}/api/v2/users/123").respond(
        json={**response, "requestId": "req_gaian_123"}
    )

    with pytest.raises(GaianError) as caught:
        client.get_user("123")

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (
        200,
        code,
        "req_gaian_123",
    )
    assert caught.value.local_request_id == route.calls.last.request.headers["X-Request-ID"]
