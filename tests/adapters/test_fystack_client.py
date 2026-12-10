import json
import logging
from pathlib import Path

import httpx
import pytest
from test_fystack_signing import (
    SECRET,
    TIMESTAMP,
    WALLETS_SIGNATURE,
    WITHDRAWAL_BODY,
    WITHDRAWAL_SIGNATURE,
)

from countersign.adapters.fystack import FystackClient, FystackError

API_KEY = "your_api_key"
BASE_URL = "https://api.enterprise-sandbox.fystack.io/api/v1"
WALLET_ID = "wallet_123"
ASSET_ID = "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b"
VAULT = "GBTESTVAULTADDRESSXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXXX"
IDEMPOTENCY_KEY = "550e8400-e29b-41d4-a716-446655440000"
WORKSPACE_ID = "your_workspace_id"
FIXTURE_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "fystack"


@pytest.fixture
def client():
    with FystackClient(API_KEY, SECRET, clock=lambda: int(TIMESTAMP) + 0.9) as api:
        yield api


def test_sends_signed_bytes_and_caller_idempotency_key(respx_mock, client):
    route = respx_mock.post(f"{BASE_URL}/wallets/{WALLET_ID}/request-withdrawal").respond(
        json={"success": True, "code": 0, "data": {"id": "withdrawal_123"}}
    )

    for _ in range(2):
        result = client.request_withdrawal(
            WALLET_ID,
            asset_id=ASSET_ID,
            amount="1.5",
            recipient_address=VAULT,
            idempotency_key=IDEMPOTENCY_KEY,
        )
        assert result["id"] == "withdrawal_123"

    assert route.call_count == 2
    for call in route.calls:
        request = call.request
        assert request.content == WITHDRAWAL_BODY
        assert request.headers["Content-Type"] == "application/json"
        assert request.headers["ACCESS-API-KEY"] == API_KEY
        assert request.headers["ACCESS-TIMESTAMP"] == TIMESTAMP
        assert request.headers["ACCESS-SIGN"] == WITHDRAWAL_SIGNATURE
        assert request.headers["X-Idempotency-Key"] == IDEMPOTENCY_KEY


@pytest.mark.parametrize("nested", [True, False], ids=["nested", "flat"])
def test_withdrawal_from_sandbox_recording(respx_mock, client, nested):
    recorded_request = json.loads((FIXTURE_DIR / "live" / "withdrawal-request.json").read_text())
    recorded_status = json.loads((FIXTURE_DIR / "live" / "withdrawal-status.json").read_text())
    withdrawal = recorded_request["withdrawal"]
    wallet_id = withdrawal["wallet_id"]
    respx_mock.post(f"{BASE_URL}/wallets/{wallet_id}/request-withdrawal").respond(
        json={"success": True, "code": 0, "data": recorded_request if nested else withdrawal}
    )
    respx_mock.get(f"{BASE_URL}/wallets/{wallet_id}/withdrawals/{recorded_status['id']}").respond(
        json={"success": True, "code": 0, "data": recorded_status}
    )

    created = client.request_withdrawal(
        wallet_id,
        asset_id=withdrawal["asset_id"],
        amount=withdrawal["amount"],
        recipient_address=withdrawal["recipient_address"],
        idempotency_key=IDEMPOTENCY_KEY,
    )
    status = client.get_withdrawal_status(wallet_id, created["id"])

    assert created == withdrawal
    assert created["status"] == "PENDING_APPROVAL"
    assert status == recorded_status
    assert status["id"] == created["id"]
    assert status["recipient_address"] == created["recipient_address"]
    assert status["status"] == "SUCCESS"


@pytest.mark.parametrize(
    "data",
    [
        {"message": SECRET},
        {"withdrawal": None},
        {"withdrawal": [SECRET]},
        {"withdrawal": {"status": "PENDING_APPROVAL", "message": SECRET}},
    ],
    ids=["missing", "null", "list", "missing-id"],
)
def test_rejects_withdrawal_response_without_object(respx_mock, client, data):
    respx_mock.post(f"{BASE_URL}/wallets/{WALLET_ID}/request-withdrawal").respond(
        201,
        json={"success": True, "data": data},
        headers={"X-Request-ID": "req_invalid_withdrawal"},
    )

    with pytest.raises(FystackError) as caught:
        client.request_withdrawal(
            WALLET_ID,
            asset_id=ASSET_ID,
            amount="1.5",
            recipient_address=VAULT,
            idempotency_key=IDEMPOTENCY_KEY,
        )

    error = caught.value
    assert (error.status, error.code, error.provider_request_id) == (
        201,
        "INVALID_RESPONSE",
        "req_invalid_withdrawal",
    )
    assert SECRET not in str(error) + repr(error)


@pytest.mark.parametrize("limit", [None, 2])
def test_wallet_list_signs_path_without_query_and_has_no_body(respx_mock, client, limit):
    path = f"{BASE_URL}/workspaces/{WORKSPACE_ID}/wallets"
    url = path if limit is None else f"{path}?limit=2"
    route = respx_mock.get(url).respond(json=[])

    assert client.list_wallets(WORKSPACE_ID, limit=limit) == []
    request = route.calls.last.request
    assert request.content == b""
    assert request.headers["ACCESS-SIGN"] == WALLETS_SIGNATURE


@pytest.mark.parametrize(
    ("method", "path", "call", "body", "response_name"),
    [
        ("GET", "networks", lambda c: c.list_networks(), None, "networks"),
        ("GET", "assets", lambda c: c.list_assets(), None, "assets"),
        (
            "GET",
            f"workspaces/{WORKSPACE_ID}/wallets",
            lambda c: c.list_wallets(WORKSPACE_ID),
            None,
            "wallets",
        ),
        (
            "POST",
            "wallets",
            lambda c: c.create_wallet("Treasury wallet", wallet_type="mpc"),
            {"name": "Treasury wallet", "wallet_type": "mpc"},
            "create_wallet",
        ),
        (
            "GET",
            f"wallets/creation-status/{WALLET_ID}",
            lambda c: c.get_wallet_creation_status(WALLET_ID),
            None,
            "wallet_creation_status",
        ),
        (
            "GET",
            f"wallets/{WALLET_ID}/withdrawals/withdrawal_123",
            lambda c: c.get_withdrawal_status(WALLET_ID, "withdrawal_123"),
            None,
            "withdrawal_status",
        ),
    ],
    ids=[
        "networks",
        "assets",
        "wallets",
        "create-wallet",
        "wallet-creation-status",
        "withdrawal-status",
    ],
)
def test_scenario_endpoints(respx_mock, client, method, path, call, body, response_name):
    responses = json.loads((FIXTURE_DIR / "responses.json").read_text())
    response = responses[response_name]
    route = respx_mock.request(method, f"{BASE_URL}/{path}").respond(json=response)

    assert call(client) == (
        response.get("data", response) if isinstance(response, dict) else response
    )
    request = route.calls.last.request
    if body is None:
        assert request.content == b""
    else:
        assert json.loads(request.content) == body
    assert request.headers["ACCESS-SIGN"]


def test_custom_base_url_includes_prefix_in_signature(respx_mock):
    route = respx_mock.get(
        "https://fystack.test/api/v1/workspaces/your_workspace_id/wallets"
    ).respond(json=[])
    with FystackClient(
        API_KEY, SECRET, base_url="https://fystack.test/api/v1/", clock=lambda: int(TIMESTAMP)
    ) as api:
        assert api.list_wallets(WORKSPACE_ID) == []

    assert route.calls.last.request.headers["ACCESS-SIGN"] == WALLETS_SIGNATURE


@pytest.mark.parametrize("status", [403, 503])
def test_api_error_exposes_safe_metadata(respx_mock, client, caplog, status):
    def respond(request):
        signature = request.headers["ACCESS-SIGN"]
        return httpx.Response(
            status,
            json={
                "success": False,
                "code": 101,
                "requestId": "req_fystack_123",
                "message": f"Echo {API_KEY} {SECRET} {signature}",
            },
        )

    route = respx_mock.get(f"{BASE_URL}/networks").mock(side_effect=respond)
    with caplog.at_level(logging.DEBUG), pytest.raises(FystackError) as caught:
        client.list_networks()

    error = caught.value
    assert (error.status, error.code, error.request_id) == (status, 101, "req_fystack_123")
    assert error.provider_request_id == "req_fystack_123"
    for value in (API_KEY, SECRET, route.calls.last.request.headers["ACCESS-SIGN"]):
        assert value not in str(error) + repr(error) + caplog.text


def test_redacts_sensitive_error_metadata(respx_mock, client):
    respx_mock.get(f"{BASE_URL}/workspaces/{WORKSPACE_ID}/wallets").respond(
        401, json={"requestId": WALLETS_SIGNATURE, "code": f"key {API_KEY}"}
    )

    with pytest.raises(FystackError) as caught:
        client.list_wallets(WORKSPACE_ID)

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (401, None, None)
    assert caught.value.provider_request_id is None


def test_non_json_error_uses_request_id_header(respx_mock, client):
    respx_mock.get(f"{BASE_URL}/networks").respond(
        502, text="gateway error", headers={"X-Request-ID": "req_proxy_123"}
    )

    with pytest.raises(FystackError) as caught:
        client.list_networks()

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (
        502,
        None,
        "req_proxy_123",
    )


@pytest.mark.parametrize(
    ("exception_type", "expected_code"),
    [(httpx.ReadTimeout, "TIMEOUT"), (httpx.ConnectError, "TRANSPORT_ERROR")],
)
def test_transport_errors_are_sanitized(respx_mock, client, caplog, exception_type, expected_code):
    def fail(request):
        raise exception_type(f"{API_KEY} {SECRET} {request.headers['ACCESS-SIGN']}")

    route = respx_mock.get(f"{BASE_URL}/networks").mock(side_effect=fail)
    with caplog.at_level(logging.DEBUG), pytest.raises(FystackError) as caught:
        try:
            client.list_networks()
        except FystackError:
            logging.getLogger(__name__).exception("Mocked request failed")
            raise

    error = caught.value
    assert (error.status, error.code, error.request_id) == (None, expected_code, None)
    assert error.provider_request_id is None
    assert error.__context__ is None
    assert route.call_count == 1
    for value in (API_KEY, SECRET, route.calls.last.request.headers["ACCESS-SIGN"]):
        assert value not in str(error) + repr(error) + caplog.text


def test_custom_host_uses_api_prefix(respx_mock):
    route = respx_mock.get("https://fystack.test/api/v1/networks").respond(json=[])

    with FystackClient(API_KEY, SECRET, base_url="https://fystack.test") as api:
        assert api.list_networks() == []

    assert route.called


@pytest.mark.parametrize(
    ("response", "code"),
    [
        ({"success": False, "code": 101}, 101),
        ({"success": True, "data": None}, "INVALID_RESPONSE"),
    ],
    ids=["logical-error", "invalid-envelope"],
)
def test_non_success_payload_with_http_200(respx_mock, client, response, code):
    respx_mock.get(f"{BASE_URL}/networks").respond(
        json={**response, "request_id": "req_fystack_123"}
    )

    with pytest.raises(FystackError) as caught:
        client.list_networks()

    assert (caught.value.status, caught.value.code, caught.value.request_id) == (
        200,
        code,
        "req_fystack_123",
    )


def test_does_not_send_withdrawal_without_idempotency_key(respx_mock, client):
    with pytest.raises(ValueError, match="requires an idempotency key"):
        client.request_withdrawal(
            WALLET_ID,
            asset_id=ASSET_ID,
            amount="1.5",
            recipient_address=VAULT,
            idempotency_key="",
        )

    assert respx_mock.calls.call_count == 0
