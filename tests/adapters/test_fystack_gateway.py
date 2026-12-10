import json
from decimal import Decimal

import pytest

from countersign.adapters.fystack import FystackClient, FystackError
from countersign.adapters.fystack.gateway import FystackCustodyGateway
from countersign.domain.payout import PolicyDenied, WithdrawalRef, WithdrawalStatus

URL = "https://api.enterprise-sandbox.fystack.io/api/v1/wallets/test-wallet"
ASSET = "e1f2a3b4-c5d6-4e7f-8a9b-0c1d2e3f4a5b"
HASH = "a" * 64
KEY = "aa749e05-841c-4010-9883-d21893741811"


@pytest.fixture
def gateway():
    with FystackClient("test-key", "test-signing-value") as client:
        yield FystackCustodyGateway(client, wallet_id="test-wallet", vault_address="test-vault")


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
