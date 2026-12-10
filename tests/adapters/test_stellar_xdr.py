from dataclasses import replace
from decimal import Context, Decimal, localcontext
from unittest.mock import Mock

import pytest
from stellar_sdk import (
    Account,
    Asset,
    Keypair,
    MuxedAccount,
    Network,
    TransactionBuilder,
    TransactionEnvelope,
)
from stellar_sdk.exceptions import BadSignatureError

from countersign.adapters.stellar import InvalidXdrError, StellarClient, XdrRejected, parse_xdr
from countersign.domain.xdr_guard import ExpectedPayment, TimeBounds, check_payment

TESTNET = Network.TESTNET_NETWORK_PASSPHRASE
MAINNET = Network.PUBLIC_NETWORK_PASSPHRASE
USDC_ISSUER = "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5"


@pytest.fixture
def vault() -> Keypair:
    return Keypair.random()


@pytest.fixture
def expected(vault: Keypair) -> ExpectedPayment:
    return ExpectedPayment(
        network_passphrase=TESTNET,
        source=vault.public_key,
        destination=Keypair.random().public_key,
        usdc_issuer=USDC_ISSUER,
        amount=Decimal("12.3456789"),
        memo="order-42",
        expires_at=1_800_000_120,
    )


def _build(expected: ExpectedPayment, mutation: str = "") -> TransactionEnvelope:
    other = Keypair.random().public_key
    source = other if mutation == "tx_source" else expected.source
    op_source = other if mutation == "op_source" else None
    if mutation == "tx_source":
        op_source = expected.source
    destination = other if mutation == "destination" else expected.destination
    if mutation == "muxed_destination":
        destination = MuxedAccount(expected.destination, 42).universal_account_id

    asset = Asset("USDC", expected.usdc_issuer)
    if mutation == "issuer":
        asset = Asset("USDC", other)
    elif mutation == "native":
        asset = Asset.native()
    elif mutation == "asset":
        asset = Asset("USDT", expected.usdc_issuer)

    amount = expected.amount + Decimal("0.0000001") if mutation == "amount" else expected.amount
    passphrase = MAINNET if mutation == "network" else TESTNET
    builder = TransactionBuilder(Account(source, 100), passphrase, base_fee=100)
    if mutation != "no_timebounds":
        max_time = {
            "timebounds": expected.expires_at + 1,
            "unbounded_time": 0,
            "earlier_deadline": expected.expires_at - 1,
        }.get(mutation, expected.expires_at)
        builder.add_time_bounds(0, max_time)

    if mutation == "memo_type":
        builder.add_id_memo(42)
    elif mutation == "hash_memo":
        builder.add_hash_memo(b"h" * 32)
    elif mutation == "return_memo":
        builder.add_return_hash_memo(b"r" * 32)
    elif mutation != "no_memo":
        memo = {
            "memo": "other order",
            "invalid_memo": b"\xff",
        }.get(mutation, expected.memo)
        builder.add_text_memo(memo)

    if mutation == "operation_type":
        builder.append_path_payment_strict_receive_op(
            destination=destination,
            send_asset=asset,
            send_max=str(amount),
            dest_asset=asset,
            dest_amount=str(amount),
            path=[],
        )
    elif mutation != "zero_operations":
        builder.append_payment_op(destination, asset, str(amount), source=op_source)
        if mutation == "extra_operation":
            builder.append_payment_op(destination, asset, str(amount))
    if mutation == "no_timebounds":
        with pytest.warns(UserWarning, match="haven't set a TimeBounds"):
            return builder.build()
    return builder.build()


@pytest.mark.parametrize(
    ("mutation", "check_name"),
    [
        ("network", "network"),
        ("zero_operations", "operation_count"),
        ("extra_operation", "operation_count"),
        ("operation_type", "operation_type"),
        ("tx_source", "source"),
        ("op_source", "source"),
        ("destination", "destination"),
        ("muxed_destination", "destination"),
        ("asset", "asset"),
        ("native", "asset"),
        ("issuer", "asset"),
        ("amount", "amount"),
        ("memo", "memo"),
        ("memo_type", "memo_type"),
        ("hash_memo", "memo_type"),
        ("return_memo", "memo_type"),
        ("no_memo", "memo_type"),
        ("invalid_memo", "memo"),
        ("timebounds", "timebounds"),
        ("no_timebounds", "timebounds"),
        ("unbounded_time", "timebounds"),
    ],
)
def test_rejects_modified_xdr_without_signing(
    mutation: str,
    check_name: str,
    expected: ExpectedPayment,
    vault: Keypair,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = _build(expected, mutation)
    unsigned_xdr = envelope.to_xdr()
    # Unsigned XDR has no network identifier. The network comes from trusted configuration.
    passphrase = envelope.network_passphrase
    parsed = parse_xdr(unsigned_xdr, passphrase)
    result = check_payment(expected, parsed)
    assert not result.ok
    assert check_name in {check.name for check in result.checks if not check.ok}
    assert len(result.checks) == 10
    if mutation == "network":
        assert unsigned_xdr == _build(expected).to_xdr()

    sign = Mock()
    monkeypatch.setattr(TransactionEnvelope, "sign", sign)
    with (
        StellarClient(
            base_url="https://horizon.example",
            network_passphrase=passphrase,
            usdc_issuer=USDC_ISSUER,
        ) as client,
        pytest.raises(XdrRejected, match=check_name) as rejected,
    ):
        client.sign_if_valid(unsigned_xdr, expected, vault.secret)
    assert rejected.value.result == result
    sign.assert_not_called()


def test_signs_valid_xdr_in_configured_network(expected: ExpectedPayment, vault: Keypair) -> None:
    envelope = _build(expected, "earlier_deadline")
    unsigned_xdr = envelope.to_xdr()
    parsed = parse_xdr(unsigned_xdr, TESTNET)
    assert parsed.source == expected.source
    assert parsed.operations[0].destination == expected.destination
    assert parsed.operations[0].amount == expected.amount
    assert parsed.memo == expected.memo
    assert parsed.timebounds == TimeBounds(0, expected.expires_at - 1)

    with StellarClient(
        base_url="https://horizon.example", network_passphrase=TESTNET, usdc_issuer=USDC_ISSUER
    ) as client:
        signed = client.sign_if_valid(unsigned_xdr, expected, vault.secret)

    signed_envelope = TransactionEnvelope.from_xdr(signed.xdr, TESTNET)
    assert signed.result.ok
    assert signed.tx_hash == envelope.hash_hex() == signed_envelope.hash_hex()
    assert signed_envelope.transaction.to_xdr_object() == envelope.transaction.to_xdr_object()
    assert len(signed_envelope.signatures) == 1
    signature = signed_envelope.signatures[0].signature
    vault.verify(signed_envelope.hash(), signature)
    with pytest.raises(BadSignatureError):
        vault.verify(TransactionEnvelope.from_xdr(signed.xdr, MAINNET).hash(), signature)


def test_stroop_precision_is_independent_of_decimal_context(
    expected: ExpectedPayment, vault: Keypair
) -> None:
    expected = replace(expected, amount=Decimal("922337203685.4775807"))
    original = _build(expected)
    unsigned_xdr = original.to_xdr()
    with (
        StellarClient(
            base_url="https://horizon.example", network_passphrase=TESTNET, usdc_issuer=USDC_ISSUER
        ) as client,
        localcontext(Context(prec=7)),
    ):
        signed = client.sign_if_valid(unsigned_xdr, expected, vault.secret)

    assert signed.tx_hash == original.hash_hex()
    assert parse_xdr(signed.xdr, TESTNET).operations[0].amount == expected.amount


@pytest.mark.parametrize(
    "reason", ["wrong_key", "wrong_configured_issuer", "presigned", "fee_bump", "invalid_xdr"]
)
def test_refuses_unsafe_signing_input(
    reason: str, expected: ExpectedPayment, vault: Keypair, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = Keypair.random()
    signer = vault
    issuer = USDC_ISSUER
    envelope = _build(expected)
    xdr_text = envelope.to_xdr()
    error, message = InvalidXdrError, "XDR"
    if reason == "wrong_key":
        signer = other
        error, message = ValueError, "vault"
    elif reason == "wrong_configured_issuer":
        issuer = other.public_key
        error, message = ValueError, "issuer"
    elif reason == "presigned":
        envelope.sign(vault)
        xdr_text = envelope.to_xdr()
        message = "unsigned"
    elif reason == "fee_bump":
        xdr_text = TransactionBuilder.build_fee_bump_transaction(
            other, 100, envelope, TESTNET
        ).to_xdr()
    else:
        xdr_text = "invalid base64!"

    sign = Mock()
    monkeypatch.setattr(TransactionEnvelope, "sign", sign)
    with (
        StellarClient(
            base_url="https://horizon.example", network_passphrase=TESTNET, usdc_issuer=issuer
        ) as client,
        pytest.raises(error, match=message),
    ):
        client.sign_if_valid(xdr_text, expected, signer.secret)
    sign.assert_not_called()
