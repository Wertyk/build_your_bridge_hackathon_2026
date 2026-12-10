import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from countersign.adapters.fystack import FystackClient, FystackError
from countersign.adapters.fystack.gateway import FystackCustodyGateway
from countersign.domain.payout import PolicyDenied, WithdrawalRef, WithdrawalStatus

WALLETS_URL = "https://api.enterprise-sandbox.fystack.io/api/v1/wallets"
URL = f"{WALLETS_URL}/test-wallet"
ASSET = "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b"
HASH = "a" * 64
KEY = "aa749e05-841c-4010-9883-d21893741811"
RECORDINGS = Path(__file__).parents[1] / "fixtures" / "fystack" / "live"
RECORDED_WALLET = "0ee555d8-80f4-4b5d-9bdc-042358fde672"
RECORDED_VAULT = "GANHYLJTMD6C2S3F5MLH3T4MH56UX5OAGJEUUXMH5FK3KYSEHVWW4VF4"
RECORDED_URL = f"{WALLETS_URL}/{RECORDED_WALLET}"
RECORDED_REF = WithdrawalRef("ab467dfb-06fb-426c-bd7f-411e09b6b6e9")


@pytest.fixture
def client():
    with FystackClient("test-key", "test-signing-value") as client:
        yield client


@pytest.fixture
def gateway(client):
    return FystackCustodyGateway(client, wallet_id="test-wallet", vault_address="test-vault")


@pytest.fixture
def recorded_gateway(client):
    return FystackCustodyGateway(client, wallet_id=RECORDED_WALLET, vault_address=RECORDED_VAULT)


def _recorded_response(name):
    data = json.loads((RECORDINGS / f"{name}.json").read_text(encoding="utf-8"))
    return {"success": True, "data": data}


def test_withdrawal_uses_vault_asset_and_persisted_idempotency_key(gateway, respx_mock):
    route = respx_mock.post(f"{URL}/request-withdrawal").respond(
        json={"id": "wd_123", "recipient_address": "test-vault"}
    )

    assert gateway.request_withdrawal(Decimal("3.0000001"), "test-vault", KEY) == WithdrawalRef(
        "wd_123"
    )
    request = route.calls.last.request
    assert request.headers["X-Idempotency-Key"] == KEY
    assert json.loads(request.content) == {
        "asset_id": ASSET,
        "amount": "3.0000001",
        "recipient_address": "test-vault",
    }


@pytest.mark.parametrize(("http_status", "error"), [(403, PolicyDenied), (504, FystackError)])
def test_only_definitive_policy_denial_maps_to_policy_denied(
    gateway, respx_mock, http_status, error
):
    respx_mock.post(f"{URL}/request-withdrawal").respond(status_code=http_status)

    with pytest.raises(error):
        gateway.request_withdrawal(Decimal(3), "test-vault", KEY)


@pytest.mark.parametrize("status", list(WithdrawalStatus))
def test_status_preserves_provider_state_and_hash(gateway, respx_mock, status):
    tx_hash = HASH if status == WithdrawalStatus.SUCCESS else None
    respx_mock.get(f"{URL}/withdrawals/wd_123").respond(
        json={
            "id": "wd_123",
            "status": status.value,
            "recipient_address": "test-vault",
            "wallet_id": "test-wallet",
            "asset_id": ASSET,
            "transaction": {"tx_hash": tx_hash} if tx_hash else None,
        }
    )

    result = gateway.withdrawal_status(WithdrawalRef("wd_123"))

    assert (result.status, result.tx_hash) == (status, tx_hash)


def test_status_rejects_a_withdrawal_to_another_recipient(gateway, respx_mock):
    respx_mock.get(f"{URL}/withdrawals/wd_123").respond(
        json={
            "id": "wd_123",
            "status": "SUCCESS",
            "recipient_address": "other-account",
            "transaction": {"tx_hash": HASH},
        }
    )

    with pytest.raises(ValueError, match="withdrawal recipient"):
        gateway.withdrawal_status(WithdrawalRef("wd_123"))


@pytest.mark.parametrize("nested", [True, False], ids=["nested", "flat"])
def test_recorded_withdrawal_request(recorded_gateway, respx_mock, nested):
    response = _recorded_response("withdrawal-request")
    if not nested:
        response["data"] = response["data"]["withdrawal"]
    route = respx_mock.post(f"{RECORDED_URL}/request-withdrawal").respond(json=response)

    assert recorded_gateway.request_withdrawal(Decimal(5), RECORDED_VAULT, KEY) == RECORDED_REF
    assert route.calls.last.request.headers["X-Idempotency-Key"] == KEY


@pytest.mark.parametrize(
    ("field", "scope"),
    [("recipient_address", "recipient"), ("wallet_id", "wallet"), ("asset_id", "asset")],
)
def test_recorded_withdrawal_request_checks_nested_scope(
    recorded_gateway, respx_mock, field, scope
):
    response = _recorded_response("withdrawal-request")
    response["data"]["withdrawal"][field] = "unexpected"
    respx_mock.post(f"{RECORDED_URL}/request-withdrawal").respond(json=response)

    with pytest.raises(ValueError, match=f"withdrawal {scope}"):
        recorded_gateway.request_withdrawal(Decimal(5), RECORDED_VAULT, KEY)


@pytest.mark.parametrize(("field", "scope"), [("wallet_id", "wallet"), ("asset_id", "asset")])
def test_incomplete_creation_requires_complete_status_scope(
    recorded_gateway, respx_mock, field, scope
):
    created = _recorded_response("withdrawal-request")
    del created["data"]["withdrawal"][field]
    respx_mock.post(f"{RECORDED_URL}/request-withdrawal").respond(json=created)
    complete = _recorded_response("withdrawal-status")
    incomplete = _recorded_response("withdrawal-status")
    del incomplete["data"][field]
    route = respx_mock.get(f"{RECORDED_URL}/withdrawals/{RECORDED_REF.id}").respond(json=incomplete)

    ref = recorded_gateway.request_withdrawal(Decimal(5), RECORDED_VAULT, KEY)
    assert ref == RECORDED_REF
    with pytest.raises(ValueError, match=f"withdrawal {scope}"):
        recorded_gateway.withdrawal_status(ref)

    route.respond(json=complete)
    status = recorded_gateway.withdrawal_status(ref)
    assert status.status == WithdrawalStatus.SUCCESS
    assert status.tx_hash == complete["data"]["transaction"]["tx_hash"]


def test_withdrawal_rejects_invalid_nested_response(recorded_gateway, respx_mock):
    response = _recorded_response("withdrawal-request")
    response["data"] = {**response["data"]["withdrawal"], "withdrawal": None}
    respx_mock.post(f"{RECORDED_URL}/request-withdrawal").respond(json=response)

    # Since TASK-8.1 the client unwraps the withdrawal and refuses a response without one.
    with pytest.raises(FystackError) as error:
        recorded_gateway.request_withdrawal(Decimal(5), RECORDED_VAULT, KEY)
    assert error.value.code == "INVALID_RESPONSE"


@pytest.mark.respx(assert_all_called=False)
@pytest.mark.parametrize("key", ["withdrawal-intent", ""])
def test_withdrawal_rejects_non_uuid_key_before_sending(gateway, respx_mock, key):
    respx_mock.post(f"{URL}/request-withdrawal").respond(
        json={"id": "wd_123", "recipient_address": "test-vault"}
    )

    with pytest.raises(ValueError, match="idempotency key must be a UUID"):
        gateway.request_withdrawal(Decimal(5), "test-vault", key)

    assert respx_mock.calls.call_count == 0


@pytest.mark.parametrize(
    ("status", "tx_hash"),
    [
        (
            WithdrawalStatus.SUCCESS,
            "88753ad39367064353791f4c6591a5e473c7390efcfd6a758d8a166059571f8b",
        ),
        (WithdrawalStatus.PENDING_APPROVAL, None),
    ],
)
def test_recorded_withdrawal_status(recorded_gateway, respx_mock, status, tx_hash):
    response = _recorded_response("withdrawal-status")
    if status == WithdrawalStatus.PENDING_APPROVAL:
        response["data"]["status"] = status.value
        del response["data"]["transaction"]
    respx_mock.get(f"{RECORDED_URL}/withdrawals/{RECORDED_REF.id}").respond(json=response)

    result = recorded_gateway.withdrawal_status(RECORDED_REF)
    assert (result.status, result.tx_hash) == (status, tx_hash)


@pytest.mark.parametrize(
    ("raw_status", "status_name"),
    [
        ("FUTURE_STATUS", "'FUTURE_STATUS'"),
        ({"detail": "Internal provider detail"}, "<missing or invalid>"),
    ],
)
def test_withdrawal_rejects_unknown_status_without_response_body(
    recorded_gateway, respx_mock, raw_status, status_name
):
    response = _recorded_response("withdrawal-status")
    response["data"]["status"] = raw_status
    response["data"]["error_reason"] = "Internal provider detail"
    respx_mock.get(f"{RECORDED_URL}/withdrawals/{RECORDED_REF.id}").respond(json=response)

    with pytest.raises(ValueError) as error:
        recorded_gateway.withdrawal_status(RECORDED_REF)

    assert str(error.value) == f"Fystack returned an unknown withdrawal status {status_name}"


def test_recorded_success_exposes_only_approved_times_and_roles(recorded_gateway, respx_mock):
    response = _recorded_response("e2e-withdrawal-status")
    record = response["data"]
    respx_mock.get(f"{RECORDED_URL}/withdrawals/{record['id']}").respond(json=response)

    result = recorded_gateway.withdrawal_status(WithdrawalRef(record["id"]))

    approved = [row for row in record["withdrawal_approvals"] if row["status"] == "APPROVED"]
    assert [(approval.at, approval.role) for approval in result.approvals] == [
        (datetime.fromisoformat(approved[0]["updated_at"]), "Fystack approver")
    ]


def test_multiple_fystack_approvals_are_numbered_in_time_order(recorded_gateway, respx_mock):
    response = _recorded_response("e2e-withdrawal-status")
    record = response["data"]
    earlier = "2026-12-10T18:31:30Z"
    first, second = record["withdrawal_approvals"]
    first.update(status="APPROVED", updated_at=earlier)
    record["withdrawal_approvals"] = [second, first]
    respx_mock.get(f"{RECORDED_URL}/withdrawals/{record['id']}").respond(json=response)

    result = recorded_gateway.withdrawal_status(WithdrawalRef(record["id"]))

    assert [(approval.role, approval.at) for approval in result.approvals] == [
        ("Fystack approver 1", datetime.fromisoformat(earlier)),
        ("Fystack approver 2", datetime.fromisoformat(second["updated_at"])),
    ]
