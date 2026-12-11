import json
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from countersign.adapters.gaian import GaianClient, GaianError
from countersign.adapters.gaian.gateway import GaianOffRampGateway
from countersign.domain.payout import GaianStatus, OrderStatus, PayoutRail
from countersign.domain.vop import BankDetails

URL = "https://sandbox.gaian.network/api/v2"
FIXTURES = Path(__file__).parents[1] / "fixtures" / "gaian" / "responses.json"


def _recorded_response(name):
    recorded = json.loads((FIXTURES.parent / "live" / f"{name}.json").read_text(encoding="utf-8"))
    if name == "parseqr-sample":
        return recorded
    return {"success": True, "requestId": f"req_{name}", "data": recorded}


@pytest.fixture
def responses():
    return json.loads(FIXTURES.read_text(encoding="utf-8"))


@pytest.fixture
def gateway():
    with GaianClient("test-key", "test-signing-value") as client:
        yield GaianOffRampGateway(client, user_id="user_123", vault_address="test-vault")


def test_parse_qr_uses_bank_response(gateway, respx_mock, responses):
    route = respx_mock.post(f"{URL}/parseQr").respond(json=responses["parse_qr"])

    assert gateway.parse_qr("TEST QR") == (
        "CÔNG TY TNHH MẪU",
        BankDetails("970407", "TEST_ACCOUNT"),
    )
    assert json.loads(route.calls.last.request.content) == {
        "qrString": "TEST QR",
        "userId": "user_123",
    }


def test_parse_qr_rejects_missing_bank_details(gateway, respx_mock, responses):
    responses["parse_qr"]["data"]["bankBin"] = None
    respx_mock.post(f"{URL}/parseQr").respond(json=responses["parse_qr"])

    with pytest.raises(ValueError, match="bank details"):
        gateway.parse_qr("TEST QR")


def test_quote_and_order_are_bound_to_stellar_usdc(gateway, respx_mock, responses):
    quote_route = respx_mock.post(f"{URL}/quote").respond(json=responses["quote"])
    order_route = respx_mock.post(f"{URL}/orders").respond(json=responses["order"])

    quote = gateway.quote("TEST QR", Decimal(250000), "VND")
    order = gateway.place_order(quote.id, "test-vault", "order-intent")

    assert json.loads(quote_route.calls.last.request.content) == {
        "qrString": "TEST QR",
        "amount": 250000,
        "chainId": 148,
        "settlementCurrency": "USDC",
        "userId": "user_123",
        "fromAddress": "test-vault",
    }
    assert json.loads(order_route.calls.last.request.content) == {"quoteId": "quote_123"}
    assert (quote.usdc_amount, quote.fiat_amount, quote.fiat_currency) == (
        Decimal("9.50"),
        Decimal(250000),
        "VND",
    )
    assert quote.expires_at == datetime(2026, 12, 9, 12, 2, tzinfo=UTC)
    assert quote.rate == Decimal(responses["quote"]["data"]["exchangeRate"])
    assert (order.status, order.memo, order.encoded_xdr) == (
        GaianStatus.AWAITING_DEPOSIT,
        "TEST_MEMO",
        "VEVTVCBYRFI=",
    )


def test_quote_rejects_another_chain(gateway, respx_mock, responses):
    responses["quote"]["data"]["chainId"] = 1
    respx_mock.post(f"{URL}/quote").respond(json=responses["quote"])

    with pytest.raises(ValueError, match="Stellar USDC"):
        gateway.quote("TEST QR", Decimal(250000), "VND")


def test_ambiguous_conflict_does_not_trigger_order_retry(gateway, respx_mock):
    route = respx_mock.post(f"{URL}/orders").respond(
        status_code=409, json={"success": False, "error": {"code": "CONFLICT"}}
    )

    with pytest.raises(GaianError):
        gateway.place_order("quote_123", "test-vault", "order-intent")
    assert gateway.recover_order("quote_123", "test-vault", "order-intent") is None
    assert route.call_count == 1
    assert len(respx_mock.calls) == 1


@pytest.mark.parametrize(
    "status", [GaianStatus.PROCESSING, GaianStatus.COMPLETED, GaianStatus.EXPIRED]
)
def test_verify_and_status_map_provider_labels(gateway, respx_mock, responses, status):
    responses["status"]["data"]["statusLabel"] = status.value
    verify = respx_mock.post(f"{URL}/orders/order_123/verify").respond(json=responses["verify"])
    respx_mock.get(f"{URL}/orders/order_123").respond(json=responses["status"])
    tx_hash = responses["verify"]["data"]["transactionHash"]

    gateway.verify("order_123", tx_hash)
    result = gateway.order_status("order_123")

    assert json.loads(verify.calls.last.request.content) == {"transactionHash": tx_hash}
    assert (result.status, result.tx_hash) == (status, tx_hash)


def test_recorded_parse_qr(gateway, respx_mock):
    response = _recorded_response("parseqr-sample")
    respx_mock.post(f"{URL}/parseQr").respond(json=response)

    assert gateway.parse_qr(response["data"]["encodedString"]) == (
        "TRAN MINH QUANG",
        BankDetails("970407", "9704000000000018"),
    )


def test_recorded_quote_keeps_seven_decimal_places(gateway, respx_mock):
    response = _recorded_response("quote-148")
    respx_mock.post(f"{URL}/quote").respond(json=response)
    qr = _recorded_response("parseqr-sample")["data"]["encodedString"]

    quote = gateway.quote(qr, Decimal(50000), "VND")

    assert quote.id == response["data"]["quoteId"]
    assert (quote.usdc_amount, quote.fiat_amount, quote.fiat_currency) == (
        Decimal("2.1313699"),
        Decimal(50000),
        "VND",
    )
    assert quote.expires_at == datetime(2026, 12, 10, 17, 56, 8, 564000, tzinfo=UTC)
    assert quote.recipient == BankDetails("970407", "9704000000000018")


def test_recorded_order_supplies_payment_terms_despite_rounded_status(gateway, respx_mock):
    response = _recorded_response("order-148")
    respx_mock.post(f"{URL}/orders").respond(json=response)
    data = response["data"]
    status = _recorded_response("order-status")
    respx_mock.get(f"{URL}/orders/{data['orderId']}").respond(json=status)

    order = gateway.place_order(
        _recorded_response("quote-148")["data"]["quoteId"], "test-vault", "order-intent"
    )
    assert (order.id, order.memo, order.deposit_address, order.encoded_xdr) == (
        data["orderId"],
        "fc6c093e946e",
        data["depositAddress"],
        data["encodedTransaction"],
    )
    assert order.settlement_amount == Decimal("2.1313699")
    assert status["data"]["settlementAmount"] == "2.131370"

    gateway.order_status(order.id)

    rail = PayoutRail("test-vault", "treasury", "testnet", "issuer")
    assert order.expected_payment(rail).amount == Decimal("2.1313699")


def test_recorded_verify(gateway, respx_mock):
    response = _recorded_response("verify-order")
    data = response["data"]
    route = respx_mock.post(f"{URL}/orders/{data['orderId']}/verify").respond(json=response)

    gateway.verify(data["orderId"], data["transactionHash"])

    assert json.loads(route.calls.last.request.content) == {
        "transactionHash": data["transactionHash"],
    }


@pytest.mark.parametrize("label", ["completed", "verified"])
def test_recorded_order_status(gateway, respx_mock, label):
    response = _recorded_response("order-status")
    data = response["data"]
    data["statusLabel"] = label
    respx_mock.get(f"{URL}/orders/{data['orderId']}").respond(json=response)

    status = gateway.order_status(data["orderId"])

    assert status == OrderStatus(GaianStatus[label.upper()], data["transactionHash"])


def test_recorded_stellar_quote_maps_the_bank_holder(gateway, respx_mock):
    response = _recorded_response("quote-148")
    respx_mock.post(f"{URL}/quote").respond(json=response)
    data = response["data"]

    quote = gateway.quote("TEST QR", Decimal(str(data["fiatAmount"])), data["fiatCurrency"])

    assert quote.recipient_name == data["qrInfo"]["beneficiaryName"]
