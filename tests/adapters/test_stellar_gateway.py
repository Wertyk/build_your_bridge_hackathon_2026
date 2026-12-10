from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock

import httpx
import pytest
from stellar_sdk import Account, Asset, Keypair, Network, TransactionBuilder, TransactionEnvelope

from countersign.adapters.stellar import StellarClient, parse_xdr
from countersign.adapters.stellar.gateway import StellarLedgerGateway
from countersign.domain.payout import LedgerStatus, PayoutRail, XdrRejected
from countersign.domain.xdr_guard import ExpectedPayment

HORIZON = "https://horizon.example"
NOW = datetime(2026, 12, 10, tzinfo=UTC)
HASH = "b" * 64


@pytest.fixture
def ledger():
    vault, treasury, issuer = (Keypair.random() for _ in range(3))
    rail = PayoutRail(
        vault.public_key, treasury.public_key, Network.TESTNET_NETWORK_PASSPHRASE, issuer.public_key
    )
    clock = Mock(now=Mock(return_value=NOW))
    with (
        StellarClient(
            base_url=HORIZON,
            network_passphrase=rail.network_passphrase,
            usdc_issuer=rail.usdc_issuer,
        ) as stellar,
        httpx.Client(base_url=HORIZON) as horizon,
    ):
        yield StellarLedgerGateway(stellar, horizon, rail, vault.secret, clock), rail


def test_checks_and_signs_guarded_xdr(ledger):
    gateway, rail = ledger
    expiry = NOW + timedelta(seconds=90)
    expected = ExpectedPayment(
        rail.network_passphrase,
        rail.vault_address,
        Keypair.random().public_key,
        rail.usdc_issuer,
        Decimal("2.0000001"),
        "order memo",
        int(expiry.timestamp()) + 10,
    )
    envelope = (
        TransactionBuilder(Account(rail.vault_address, 4), rail.network_passphrase, base_fee=100)
        .add_time_bounds(0, int(expiry.timestamp()))
        .add_text_memo(expected.memo)
        .append_payment_op(
            expected.destination, Asset("USDC", rail.usdc_issuer), str(expected.amount)
        )
        .build()
    )

    assert gateway.check_xdr(envelope.to_xdr(), expected).ok
    signed = gateway.sign_if_valid(envelope.to_xdr(), expected)
    assert signed.tx_hash == envelope.hash_hex()
    assert signed.expires_at == expiry
    parsed = TransactionEnvelope.from_xdr(signed.xdr, rail.network_passphrase)
    assert len(parsed.signatures) == 1
    Keypair.from_public_key(rail.vault_address).verify(
        parsed.hash(), parsed.signatures[0].signature
    )
    with pytest.raises(XdrRejected):
        gateway.sign_if_valid(envelope.to_xdr(), replace(expected, amount=Decimal(3)))
    with pytest.raises(XdrRejected):
        gateway.check_xdr("invalid xdr", expected)


def test_missing_timebounds_rejected_before_signing(ledger, monkeypatch):
    gateway, rail = ledger
    expected = ExpectedPayment(
        rail.network_passphrase,
        rail.vault_address,
        rail.treasury_address,
        rail.usdc_issuer,
        Decimal(2),
        "order memo",
        int(NOW.timestamp()) + 90,
    )
    builder = (
        TransactionBuilder(Account(rail.vault_address, 4), rail.network_passphrase, base_fee=100)
        .add_text_memo(expected.memo)
        .append_payment_op(expected.destination, Asset("USDC", rail.usdc_issuer), "2")
    )
    with pytest.warns(UserWarning, match="haven't set a TimeBounds"):
        envelope = builder.build()
    signer = Mock()
    monkeypatch.setattr(StellarClient, "sign_if_valid", signer)

    with pytest.raises(XdrRejected, match="timebounds"):
        gateway.sign_if_valid(envelope.to_xdr(), expected)

    signer.assert_not_called()


@pytest.mark.parametrize("successful", [True, False])
def test_maps_indexed_horizon_outcome(ledger, respx_mock, successful):
    gateway, _ = ledger
    respx_mock.get(f"{HORIZON}/transactions/{HASH}").respond(json={"successful": successful})

    assert gateway.find_transaction(HASH) == (
        LedgerStatus.CONFIRMED if successful else LedgerStatus.FAILED
    )


@pytest.mark.parametrize(
    ("close_offset", "appears", "status"),
    [
        (0, False, LedgerStatus.NOT_FOUND),
        (1, False, LedgerStatus.EXPIRED),
        (1, True, LedgerStatus.CONFIRMED),
    ],
)
def test_expiry_requires_indexed_ledger_and_second_lookup(
    ledger, respx_mock, close_offset, appears, status
):
    gateway, _ = ledger
    responses = [httpx.Response(404)]
    if close_offset:
        responses.append(
            httpx.Response(200, json={"successful": True}) if appears else httpx.Response(404)
        )
    tx = respx_mock.get(f"{HORIZON}/transactions/{HASH}").mock(side_effect=responses)
    close_time = NOW + timedelta(seconds=close_offset)
    respx_mock.get(f"{HORIZON}/ledgers", params={"order": "desc", "limit": "1"}).respond(
        json={"_embedded": {"records": [{"closed_at": close_time.isoformat()}]}}
    )

    assert gateway.find_transaction(HASH, expires_at=NOW) == status
    assert tx.call_count == len(responses)


def test_prepare_remainder_uses_vault_sequence_and_usdc(ledger, respx_mock):
    gateway, rail = ledger
    respx_mock.get(f"{HORIZON}/accounts/{rail.vault_address}").respond(
        json={
            "sequence": "42",
            "balances": [
                {
                    "asset_type": "credit_alphanum4",
                    "asset_code": "USDC",
                    "asset_issuer": rail.usdc_issuer,
                    "balance": "4.0000001",
                    "limit": "10",
                    "is_authorized": True,
                }
            ],
        }
    )

    assert gateway.usdc_balance(rail.vault_address) == Decimal("4.0000001")
    refund = gateway.prepare_remainder(Decimal("0.1234567"), rail.treasury_address)
    parsed = parse_xdr(refund.xdr, rail.network_passphrase)
    assert len(parsed.operations) == 1
    operation = parsed.operations[0]
    assert (parsed.source, operation.destination, operation.asset_issuer, operation.amount) == (
        rail.vault_address,
        rail.treasury_address,
        rail.usdc_issuer,
        Decimal("0.1234567"),
    )
    assert (
        TransactionEnvelope.from_xdr(refund.xdr, rail.network_passphrase).transaction.sequence == 43
    )
    assert len(respx_mock.calls) == 2
    respx_mock.post(f"{HORIZON}/transactions").respond(json={"hash": refund.tx_hash})
    assert gateway.submit(refund.xdr) == refund.tx_hash
